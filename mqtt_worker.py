import paho.mqtt.client as mqtt
import json
import logging
import os
import threading
from datetime import datetime
from typing import Callable, Dict, Any

logger = logging.getLogger(__name__)

class MQTTWorker:
    """
    MQTT Worker pro zpracovÃ¡nÃ­ zprÃ¡v z mikroskopÅ¯.
    
    Architektura:
    - PoslouchÃ¡ na topic: microscope/{device_id}/status/#
    - ZpracovÃ¡vÃ¡: online, position, detection
    - UklÃ¡dÃ¡ data do PostgreSQL pÅ™es registrovanÃ© handlery
    """
    
    def __init__(self, broker: str, port: int = 1883):
        self.broker = broker
        self.port = port
        self.client = mqtt.Client(client_id="cloud_backend", clean_session=False)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.on_disconnect = self._on_disconnect
        self.message_handlers: Dict[str, Callable] = {}
        self.is_connected = False
        self._lock = threading.Lock()

    def _on_connect(self, client, userdata, flags, rc):
        """Callback pÅ™i pÅ™ipojenÃ­ k MQTT brokeru"""
        if rc == 0:
            self.is_connected = True
            logger.info(f"âœ… MQTT Connected to {self.broker}:{self.port}")
            
            # Subscribe na vÅ¡echny mikroskopy
            client.subscribe("microscope/+/status/#", qos=1)
            logger.info("ðŸ“¡ Subscribed to: microscope/+/status/#")
        else:
            logger.error(f"âŒ MQTT Connection failed with code {rc}")
            self.is_connected = False

    def _on_disconnect(self, client, userdata, rc):
        """Callback pÅ™i odpojenÃ­"""
        self.is_connected = False
        if rc != 0:
            logger.warning(f"âš ï¸ MQTT Unexpected disconnect. Reconnecting...")

    def _on_message(self, client, userdata, msg):
        """
        ZpracovÃ¡nÃ­ pÅ™Ã­chozÃ­ MQTT zprÃ¡vy.
        
        Topic format: microscope/{device_id}/status/{message_type}
        PÅ™Ã­klady:
        - microscope/rpi001/status/online
        - microscope/rpi001/status/detection
        - microscope/rpi001/status/position
        """
        try:
            # ParsovÃ¡nÃ­ topic
            topic_parts = msg.topic.split("/")
            if len(topic_parts) < 4:
                logger.warning(f"Invalid topic format: {msg.topic}")
                return
            
            device_id = topic_parts[1]
            message_type = topic_parts[3]
            
            # DekÃ³dovÃ¡nÃ­ payload
            try:
                payload = json.loads(msg.payload.decode('utf-8'))
            except json.JSONDecodeError:
                logger.error(f"Failed to decode JSON from {msg.topic}")
                return
            
            # NajÃ­t handler pro danÃ½ message_type
            handler = self.message_handlers.get(message_type)
            if handler:
                try:
                    handler(device_id, payload)
                    logger.debug(f"âœ“ Handled {message_type} from {device_id}")
                except Exception as e:
                    logger.error(f"âŒ Handler error for {message_type}: {str(e)}", exc_info=True)
            else:
                logger.debug(f"No handler for message_type: {message_type}")
                
        except Exception as e:
            logger.error(f"Error processing message from {msg.topic}: {str(e)}", exc_info=True)

    def register_handler(self, message_type: str, handler: Callable[[str, Dict], None]):
        """
        Registrace handleru pro specifickÃ½ typ zprÃ¡vy.
        
        Args:
            message_type: Typ zprÃ¡vy (napÅ™. 'detection', 'online', 'position')
            handler: Funkce s signaturu (device_id: str, payload: dict) -> None
        """
        with self._lock:
            self.message_handlers[message_type] = handler
            logger.info(f"ðŸ“ Registered handler for: {message_type}")

    def publish(self, topic: str, payload: dict, qos: int = 1) -> bool:
        """
        PublikovÃ¡nÃ­ zprÃ¡vy na MQTT topic.
        
        Args:
            topic: MQTT topic (napÅ™. 'microscope/rpi001/motor/move')
            payload: Dictionary s daty (bude serializovÃ¡n do JSON)
            qos: Quality of Service (0, 1, 2)
            
        Returns:
            True pokud se povedlo odeslat
        """
        if not self.is_connected:
            logger.warning("âš ï¸ Cannot publish - MQTT not connected")
            return False
        
        try:
            result = self.client.publish(topic, json.dumps(payload), qos=qos)
            if result.rc == mqtt.MQTT_ERR_SUCCESS:
                logger.debug(f"ðŸ“¤ Published to {topic}")
                return True
            else:
                logger.error(f"Failed to publish to {topic}: {result.rc}")
                return False
        except Exception as e:
            logger.error(f"Publish error: {str(e)}")
            return False

    def start(self):
        """SpuÅ¡tÄ›nÃ­ MQTT klienta"""
        try:
            logger.info(f"ðŸš€ Starting MQTT worker - connecting to {self.broker}:{self.port}")
            self.client.connect(self.broker, self.port, keepalive=60)
            self.client.loop_start()
        except Exception as e:
            logger.error(f"Failed to start MQTT worker: {str(e)}")
            raise

    def stop(self):
        """ZastavenÃ­ MQTT klienta"""
        logger.info("ðŸ›‘ Stopping MQTT worker")
        self.client.loop_stop()
        self.client.disconnect()
        self.is_connected = False

# ==================== GlobÃ¡lnÃ­ instance ====================

mqtt_worker = MQTTWorker(
    broker=os.getenv("MQTT_BROKER", "mosquitto"),
    port=int(os.getenv("MQTT_PORT", 1883))
)

# ==================== Message Handlers ====================

def handle_device_online(device_id: str, payload: Dict[str, Any]):
    """
    Handler pro zprÃ¡vu o pÅ™ipojenÃ­ mikroskopu.
    
    Payload oÄekÃ¡vÃ¡:
    {
        "firmware_version": "1.0.0",
        "hardware_version": "v2",
        "ip": "192.168.1.100"
    }
    """
    from database import SessionLocal
    from models import Device
    import hashlib
    
    logger.info(f"ðŸŸ¢ Device {device_id} came online")
    logger.debug(f"Payload: {payload}")
    
    db = SessionLocal()
    try:
        device = db.query(Device).filter(Device.device_id == device_id).first()
        if device:
            device.last_seen = datetime.utcnow()
            device.is_active = True
            device.firmware_version = payload.get("firmware_version")
            device.hardware_version = payload.get("hardware_version")
            
            # Hash IP adresy pro privacy
            if "ip" in payload:
                device.last_ip_hash = hashlib.sha256(payload["ip"].encode()).hexdigest()
            
            db.commit()
            logger.info(f"âœ… Updated device {device_id} in database")
        else:
            logger.warning(f"âš ï¸ Device {device_id} not registered in database")
    except Exception as e:
        logger.error(f"Error updating device {device_id}: {str(e)}")
        db.rollback()
    finally:
        db.close()

def handle_device_position(device_id: str, payload: Dict[str, Any]):
    """
    Handler pro pozici motoru.
    
    Payload:
    {
        "x": 1000,
        "y": 2000,
        "z": 500
    }
    """
    logger.debug(f"ðŸ“ Device {device_id} position: {payload}")
    # Pokud budete chtÃ­t uklÃ¡dat historii pozic, pÅ™idejte tabulku MotorPosition

def handle_detection(device_id: str, payload: Dict[str, Any]):
    """
    KRITICKÃ HANDLER - UklÃ¡dÃ¡nÃ­ vÃ½sledkÅ¯ AI detekce do databÃ¡ze.
    
    Payload oÄekÃ¡vÃ¡:
    {
        "detector_type": "yolov8_tflite",
        "detection_data": {...},  # detaily o bounding boxes
        "total_objects": 15,
        "class_counts": {"RBC": 12, "WBC": 2, "platelet": 1},
        "inference_time_ms": 145.3,
        "fps": 6.8,
        "image_storage_path": "images/2025/02/13/rpi001_1234567890.jpg",
        "image_thumbnail_url": "http://minio:9000/...",
        "microscope_metadata": {
            "position": {"x": 1000, "y": 2000, "z": 500},
            "magnification": "40x"
        }
    }
    """
    from database import SessionLocal
    from models import Device, Detection
    
    logger.info(f"ðŸ”¬ Detection received from {device_id}")
    
    db = SessionLocal()
    try:
        # NajÃ­t device v databÃ¡zi
        device = db.query(Device).filter(Device.device_id == device_id).first()
        if not device:
            logger.error(f"âŒ Device {device_id} not found in database")
            return
        
        # VytvoÅ™enÃ­ zÃ¡znamu detekce
        detection = Detection(
            user_id=device.owner_id,
            device_id=device.id,
            timestamp=datetime.utcnow(),
            detector_type=payload.get("detector_type", "unknown"),
            detection_data=payload.get("detection_data", {}),
            total_objects=payload.get("total_objects", 0),
            class_counts=payload.get("class_counts", {}),
            inference_time_ms=payload.get("inference_time_ms", 0.0),
            fps=payload.get("fps", 0.0),
            image_storage_provider=payload.get("image_storage_provider", "minio"),
            image_storage_path=payload.get("image_storage_path", ""),
            image_thumbnail_url=payload.get("image_thumbnail_url"),
            microscope_metadata=payload.get("microscope_metadata")
        )
        
        db.add(detection)
        db.commit()
        db.refresh(detection)
        
        logger.info(f"âœ… Saved detection ID {detection.id} from {device_id}")
        logger.debug(f"   Objects: {detection.total_objects}, Classes: {detection.class_counts}")
        
    except Exception as e:
        logger.error(f"âŒ Error saving detection from {device_id}: {str(e)}", exc_info=True)
        db.rollback()
    finally:
        db.close()
