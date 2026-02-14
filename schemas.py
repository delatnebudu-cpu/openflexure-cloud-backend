from pydantic import BaseModel, Field
from typing import List, Optional, Dict
from datetime import datetime

# ==================== User Schemas ====================

class UserCreate(BaseModel):
    """Request pro registraci nového uživatele"""
    auth_provider: str = Field(..., description="OAuth provider: google, github, apple")
    auth_provider_id: str = Field(..., description="OAuth provider user ID (will be hashed)")
    consent_data_sharing: bool = False
    consent_location_sharing: bool = False
    consent_ai_analysis: bool = True
    parent_consent: bool = False
    parent_email: Optional[str] = None

class UserResponse(BaseModel):
    """Response s uživatelskými daty"""
    id: int
    pseudonym_id: str
    auth_provider: str
    consent_data_sharing: bool
    consent_location_sharing: bool
    consent_ai_analysis: bool
    created_at: datetime
    last_active: datetime
    
    class Config:
        from_attributes = True

# ==================== Device Schemas ====================

class DeviceRegister(BaseModel):
    """Request pro registraci nového mikroskopu"""
    device_id: str = Field(..., description="Unique device ID, např. 'rpi001'")
    device_name: str = Field(..., description="Human-readable name, např. 'Lab Microscope A'")
    hardware_version: Optional[str] = "v2"
    firmware_version: Optional[str] = "1.0.0"

class DeviceOut(BaseModel):
    """Response s údaji o mikroskopu"""
    id: int
    device_id: str
    device_name: str
    hardware_version: Optional[str]
    firmware_version: Optional[str]
    is_active: bool
    last_seen: datetime
    registered_at: datetime
    
    class Config:
        from_attributes = True

# ==================== Motor Control Schemas ====================

class MotorMoveCommand(BaseModel):
    """Příkaz k pohybu motorů"""
    id: str = Field(default_factory=lambda: f"cmd_{datetime.utcnow().timestamp()}")
    x: Optional[int] = None
    y: Optional[int] = None
    z: Optional[int] = None
    relative: bool = False  # True = relativní pohyb, False = absolutní

class CameraCaptureCommand(BaseModel):
    """Příkaz k zachycení snímku"""
    id: str = Field(default_factory=lambda: f"capture_{datetime.utcnow().timestamp()}")
    resolution: str = "1920x1080"
    auto_detect: bool = True  # Automaticky spustit detekci po zachycení

# ==================== Detection Schemas ====================

class DetectionBase(BaseModel):
    """Základní struktura detekce"""
    total_objects: int
    class_counts: Dict[str, int]
    inference_time_ms: float
    fps: float

class DetectionOut(DetectionBase):
    """Response s kompletními daty detekce"""
    id: int
    timestamp: datetime
    detector_type: str
    image_thumbnail_url: Optional[str]
    
    class Config:
        from_attributes = True
