from fastapi import FastAPI, Depends, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from sqlalchemy import func
import os
import hashlib
import uuid
from datetime import datetime, timedelta
from typing import Dict, Any

# Opravené importy - bez prefixu backend_
from database import engine, get_db, init_db
from models import User, Device, Detection
from schemas import UserCreate, UserResponse, DeviceRegister, MotorMoveCommand, CameraCaptureCommand
from mqtt_worker import mqtt_worker

app = FastAPI(title="OpenFlexure Cloud API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("ALLOWED_ORIGINS", "http://localhost:3000").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
async def startup_event():
    """Inicializace databáze a MQTT workera při startu"""
    init_db()
    mqtt_worker.start()
    
    # Registrace handlerů pro MQTT zprávy
    # Poznámka: message_type odpovídá poslední části topic: microscope/{device_id}/status/{message_type}
    from mqtt_worker import handle_device_online, handle_device_position, handle_detection
    mqtt_worker.register_handler("online", handle_device_online)
    mqtt_worker.register_handler("position", handle_device_position)
    mqtt_worker.register_handler("detection", handle_detection)

@app.on_event("shutdown")
async def shutdown_event():
    """Korektní ukončení MQTT spojení"""
    mqtt_worker.stop()

# ==================== User Management ====================

@app.post("/api/users/register", response_model=UserResponse)
def register_user(user: UserCreate, db: Session = Depends(get_db)):
    """Registrace nového uživatele nebo vrácení existujícího"""
    id_hash = hashlib.sha256(user.auth_provider_id.encode()).hexdigest()
    existing = db.query(User).filter(User.auth_provider_id_hash == id_hash).first()
    if existing: 
        # Aktualizace last_active
        existing.last_active = datetime.utcnow()
        db.commit()
        return existing
    
    new_user = User(
        pseudonym_id=f"user_{uuid.uuid4().hex[:12]}",
        auth_provider=user.auth_provider,
        auth_provider_id_hash=id_hash,
        consent_data_sharing=user.consent_data_sharing,
        consent_location_sharing=user.consent_location_sharing,
        consent_ai_analysis=user.consent_ai_analysis,
        consent_timestamp=datetime.utcnow(),
        parent_consent=user.parent_consent,
        parent_email_hash=hashlib.sha256(user.parent_email.encode()).hexdigest() if user.parent_email else None
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return new_user

# ==================== Device Management ====================

@app.post("/api/devices/register")
def register_device(device: DeviceRegister, user_id: int, db: Session = Depends(get_db)):
    """Registrace nového mikroskopu"""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    existing_device = db.query(Device).filter(Device.device_id == device.device_id).first()
    if existing_device:
        existing_device.last_seen = datetime.utcnow()
        existing_device.is_active = True
        db.commit()
        return {"status": "device_reactivated", "device_id": existing_device.device_id}
    
    new_device = Device(
        device_id=device.device_id,
        device_name=device.device_name,
        hardware_version=device.hardware_version,
        firmware_version=device.firmware_version,
        owner_id=user.id
    )
    db.add(new_device)
    db.commit()
    db.refresh(new_device)
    return {"status": "registered", "device_id": new_device.device_id}

# ==================== Motor Control ====================

@app.post("/api/devices/{device_id}/move")
def move_device(device_id: str, command: MotorMoveCommand):
    """Poslání příkazu k pohybu motoru přes MQTT"""
    if mqtt_worker.publish(f"microscope/{device_id}/motor/move", command.dict()):
        return {"status": "sent", "command_id": command.id}
    raise HTTPException(status_code=503, detail="MQTT broker unavailable")

@app.post("/api/devices/{device_id}/capture")
def capture_image(device_id: str, command: CameraCaptureCommand):
    """Poslání příkazu k zachycení snímku přes MQTT"""
    if mqtt_worker.publish(f"microscope/{device_id}/camera/capture", command.dict()):
        return {"status": "sent", "command_id": command.id}
    raise HTTPException(status_code=503, detail="MQTT broker unavailable")

# ==================== Detection Statistics ====================

@app.get("/api/devices/{device_id}/stats/24h")
def get_device_stats_24h(device_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Vrátí statistiku detekcí pro konkrétní mikroskop za posledních 24 hodin.
    
    Zahrnuje:
    - Celkový počet detekcí
    - Průměrný inference time
    - Průměrné FPS
    - Rozložení tříd objektů (RBC, WBC, platelets)
    - Časovou sérii (po hodinách)
    """
    # Validace zařízení
    device = db.query(Device).filter(Device.device_id == device_id).first()
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    
    # Časové okno - posledních 24 hodin
    time_threshold = datetime.utcnow() - timedelta(hours=24)
    
    # Základní query
    detections = db.query(Detection).filter(
        Detection.device_id == device.id,
        Detection.timestamp >= time_threshold
    ).all()
    
    if not detections:
        return {
            "device_id": device_id,
            "period": "24h",
            "total_detections": 0,
            "avg_inference_time_ms": 0,
            "avg_fps": 0,
            "class_distribution": {},
            "hourly_breakdown": []
        }
    
    # Výpočet základních metrik
    total_detections = len(detections)
    avg_inference = sum(d.inference_time_ms for d in detections if d.inference_time_ms) / total_detections
    avg_fps = sum(d.fps for d in detections if d.fps) / total_detections
    
    # Agregace class_counts
    class_totals = {}
    for detection in detections:
        if detection.class_counts:
            for cls, count in detection.class_counts.items():
                class_totals[cls] = class_totals.get(cls, 0) + count
    
    # Hodinové rozdělení (groupby hour)
    hourly_data = {}
    for detection in detections:
        hour_key = detection.timestamp.replace(minute=0, second=0, microsecond=0)
        if hour_key not in hourly_data:
            hourly_data[hour_key] = {
                "timestamp": hour_key.isoformat(),
                "count": 0,
                "objects_detected": 0
            }
        hourly_data[hour_key]["count"] += 1
        hourly_data[hour_key]["objects_detected"] += detection.total_objects
    
    hourly_breakdown = sorted(hourly_data.values(), key=lambda x: x["timestamp"])
    
    return {
        "device_id": device_id,
        "device_name": device.device_name,
        "period": "24h",
        "total_detections": total_detections,
        "avg_inference_time_ms": round(avg_inference, 2),
        "avg_fps": round(avg_fps, 2),
        "total_objects_detected": sum(d.total_objects for d in detections),
        "class_distribution": class_totals,
        "hourly_breakdown": hourly_breakdown,
        "first_detection": min(d.timestamp for d in detections).isoformat(),
        "last_detection": max(d.timestamp for d in detections).isoformat()
    }

@app.get("/api/devices/{device_id}/detections/recent")
def get_recent_detections(
    device_id: str, 
    limit: int = Query(default=50, le=500),
    db: Session = Depends(get_db)
):
    """
    Vrátí posledních N detekcí pro daný mikroskop.
    Užitečné pro živý feed nebo debugging.
    """
    device = db.query(Device).filter(Device.device_id == device_id).first()
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    
    detections = db.query(Detection).filter(
        Detection.device_id == device.id
    ).order_by(Detection.timestamp.desc()).limit(limit).all()
    
    return {
        "device_id": device_id,
        "count": len(detections),
        "detections": [
            {
                "id": d.id,
                "timestamp": d.timestamp.isoformat(),
                "total_objects": d.total_objects,
                "class_counts": d.class_counts,
                "inference_time_ms": d.inference_time_ms,
                "fps": d.fps,
                "image_thumbnail_url": d.image_thumbnail_url
            }
            for d in detections
        ]
    }

# ==================== Health Check ====================

@app.get("/health")
def health_check():
    """Health check endpoint pro monitoring"""
    return {
        "status": "healthy",
        "mqtt_connected": mqtt_worker.is_connected,
        "timestamp": datetime.utcnow().isoformat()
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
