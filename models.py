from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey, JSON, Boolean, Text
from sqlalchemy.orm import relationship
from database import Base
from datetime import datetime

class User(Base):
    """
    Uživatelé platformy - plně GDPR compliant.
    
    Privacy-first design:
    - auth_provider_id je hashovaný (SHA256)
    - parent_email je hashovaný
    - pseudonym_id je generovaný UUID (žádná PII)
    """
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, index=True)
    pseudonym_id = Column(String(50), unique=True, nullable=False, index=True)
    
    # OAuth/Auth0 metadata (hashované)
    auth_provider = Column(String(20), nullable=False)  # google, github, apple
    auth_provider_id_hash = Column(String(64), unique=True, nullable=False, index=True)
    
    # GDPR Consents
    consent_data_sharing = Column(Boolean, default=False)
    consent_location_sharing = Column(Boolean, default=False)
    consent_ai_analysis = Column(Boolean, default=True)
    consent_timestamp = Column(DateTime, default=datetime.utcnow)
    
    # Pro nezletilé - vyžaduje souhlas rodiče
    parent_consent = Column(Boolean, default=False)
    parent_email_hash = Column(String(64), nullable=True)
    
    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)
    last_active = Column(DateTime, default=datetime.utcnow)
    
    # Vztahy
    devices = relationship("Device", back_populates="owner")
    detections = relationship("Detection", back_populates="user")

class Device(Base):
    """
    Registrovaná mikroskopická zařízení (Raspberry Pi).
    """
    __tablename__ = "devices"
    
    id = Column(Integer, primary_key=True, index=True)
    device_id = Column(String(50), unique=True, nullable=False, index=True)  # např. "rpi001"
    device_name = Column(String(100), nullable=False)
    
    # Hardware metadata
    hardware_version = Column(String(20))  # v1, v2, v3
    firmware_version = Column(String(20))  # 1.0.0, 1.2.3
    
    # Status
    is_active = Column(Boolean, default=True)
    last_seen = Column(DateTime, default=datetime.utcnow)
    last_ip_hash = Column(String(64), nullable=True)  # Privacy: hashovaná IP
    
    # Vlastnictví
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    
    # Metadata
    registered_at = Column(DateTime, default=datetime.utcnow)
    
    # Vztahy
    owner = relationship("User", back_populates="devices")
    detections = relationship("Detection", back_populates="device")

class Detection(Base):
    """
    Výsledky AI detekce z mikroskopů.
    
    Ukládá kompletní metadata pro analýzu:
    - Detekované objekty (RBC, WBC, platelets)
    - Performance metriky (inference time, FPS)
    - Odkazy na uložené obrázky
    - Mikroskopická metadata (pozice, zvětšení)
    """
    __tablename__ = "detections"
    
    id = Column(Integer, primary_key=True, index=True)
    
    # Foreign keys
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    device_id = Column(Integer, ForeignKey("devices.id"), nullable=False)
    
    # Časová značka
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)
    
    # Typ detektoru
    detector_type = Column(String(50), default="yolov8_tflite")
    
    # Detekční data - kompletní JSON s bounding boxy
    detection_data = Column(JSON)  # {"boxes": [...], "confidences": [...]}
    
    # Agregované metriky
    total_objects = Column(Integer, default=0)
    class_counts = Column(JSON)  # {"RBC": 12, "WBC": 2, "platelet": 1}
    
    # Performance metriky
    inference_time_ms = Column(Float)
    fps = Column(Float)
    
    # Image storage
    image_storage_provider = Column(String(20), default="minio")  # minio, s3, azure
    image_storage_path = Column(Text)  # Plná cesta k obrázku
    image_thumbnail_url = Column(Text, nullable=True)  # URL pro náhled
    
    # Mikroskopická metadata
    microscope_metadata = Column(JSON)  # {"position": {x, y, z}, "magnification": "40x"}
    
    # Vztahy
    user = relationship("User", back_populates="detections")
    device = relationship("Device", back_populates="detections")
