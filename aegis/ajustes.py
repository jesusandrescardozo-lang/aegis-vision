"""
=============================================================================
AEGIS VISION — Configuración tipada con Pydantic (Settings)
=============================================================================
Modelos de validación para toda la configuración del sistema.
Permite:
- Validación automática de tipos y rangos
- Valores por defecto declarativos
- Migración suave desde dict (config.json legacy)
- Serialización a dict para API/JSON
=============================================================================
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

# pydantic_settings es opcional (solo para Settings/env vars)
# Se importa lazy en get_settings()/init_settings()
try:
    from pydantic_settings import BaseSettings, SettingsConfigDict
    _PYDANTIC_SETTINGS_DISPONIBLE = True
except ImportError:
    BaseSettings = object  # type: ignore
    SettingsConfigDict = dict  # type: ignore
    _PYDANTIC_SETTINGS_DISPONIBLE = False


# =============================================================================
# Sub-modelos por sección
# =============================================================================

class ConfigCamara(BaseModel):
    """Configuración de la fuente de video (Dispositivo 1)."""
    tipo: Literal["usb", "ip", "archivo"] = "usb"
    indice: int = Field(ge=0, default=0)
    url: str = ""
    ancho: int = Field(gt=0, default=640)
    alto: int = Field(gt=0, default=480)


class ConfigDeteccion(BaseModel):
    """Pipeline de detección de movimiento."""
    metodo_sustraccion: Literal["abs", "mog2", "knn"] = "mog2"
    sensibilidad: int = Field(ge=5, le=80, default=28)          # ABS threshold
    area_minima: int = Field(ge=50, default=2200)               # px²
    var_threshold: int = Field(ge=1, default=50)                # MOG2
    dist_threshold: int = Field(ge=1, default=400)              # KNN
    frames_confirmacion: int = Field(ge=1, le=30, default=3)    # frames
    umbral_confianza: float = Field(ge=0.0, le=1.0, default=0.6)
    modo_ia: Literal["hog", "modelo", "hibrido"] = "hibrido"
    solo_personas: bool = True
    alto_minimo_persona: int = Field(ge=20, le=500, default=80)
    aspecto_min: float = Field(gt=0.0, le=1.0, default=0.15)
    aspecto_max: float = Field(gt=0.0, le=1.0, default=0.9)
    cooldown_evento: float = Field(ge=0.0, default=10.0)        # segundos
    cooldown_movimiento: float = Field(ge=0.0, default=30.0)    # segundos

    @field_validator("aspecto_max")
    @classmethod
    def _validar_aspecto_max(cls, v: float, info) -> float:
        if "aspecto_min" in info.data and v <= info.data["aspecto_min"]:
            raise ValueError("aspecto_max debe ser > aspecto_min")
        return v


class ConfigZona(BaseModel):
    """Zona de vigilancia (ROI) en coordenadas normalizadas 0-1."""
    activa: bool = False
    nombre: str = "Pasillo de acceso"
    x: float = Field(ge=0.0, le=1.0, default=0.0)
    y: float = Field(ge=0.0, le=1.0, default=0.0)
    w: float = Field(ge=0.0, le=1.0, default=1.0)
    h: float = Field(ge=0.0, le=1.0, default=1.0)

    @model_validator(mode="after")
    def _validar_tamano(self) -> "ConfigZona":
        if self.x + self.w > 1.0:
            self.w = 1.0 - self.x
        if self.y + self.h > 1.0:
            self.h = 1.0 - self.y
        return self


class ConfigAlertas(BaseModel):
    """Alertas y notificaciones."""
    sonido: bool = True
    evidencia: bool = True
    proyector: bool = True


class ConfigProyector(BaseModel):
    """Dispositivo 2: Proyector de imagen de alerta."""
    imagen: str = "imagen_proyeccion.jpg"
    duracion: int = Field(ge=1, le=300, default=10)     # segundos
    monitor: int = Field(ge=0, default=1)               # 0=principal, 1=secundario
    pantalla_completa: bool = True


class ConfigIA(BaseModel):
    """Entrenamiento automático de la IA propia."""
    auto_persona: bool = True
    auto_fondo: bool = False
    max_muestras: int = Field(ge=10, le=5000, default=500)
    cooldown_muestra: float = Field(ge=0.0, default=8.0)  # segundos


class ConfigServidor(BaseModel):
    """Servidor Flask (API REST + Web UI)."""
    host: str = "127.0.0.1"
    puerto: int = Field(ge=1, le=65535, default=5000)


class ConfigVista(BaseModel):
    """Preferencias de visualización."""
    modo: int = Field(ge=0, le=2, default=0)


# =============================================================================
# Modelo raíz
# =============================================================================

class ConfiguracionSistema(BaseModel):
    """Configuración completa del sistema AEGIS VISION."""
    camara: ConfigCamara = ConfigCamara()
    deteccion: ConfigDeteccion = ConfigDeteccion()
    zona: ConfigZona = ConfigZona()
    alertas: ConfigAlertas = ConfigAlertas()
    proyector: ConfigProyector = ConfigProyector()
    ia: ConfigIA = ConfigIA()
    servidor: ConfigServidor = ConfigServidor()
    vista: ConfigVista = ConfigVista()

    # ----------------------------------------------------------------------
    # Conversión a/desde dict (compatibilidad con Configuracion legacy)
    # ----------------------------------------------------------------------
    def a_dict(self) -> dict[str, Any]:
        """Serializa a dict anidado compatible con JSON/config.json."""
        return self.model_dump(mode="python")

    @classmethod
    def desde_dict(cls, datos: dict[str, Any]) -> "ConfiguracionSistema":
        """Crea instancia desde dict (deep-merge con defaults)."""
        # Pydantic ignora claves extra por defecto; usamos model_validate
        # con validación laxa para migración gradual
        return cls.model_validate(datos, strict=False)


# =============================================================================
# Settings globales (para .env, variables de entorno, etc.)
# =============================================================================

if _PYDANTIC_SETTINGS_DISPONIBLE:
    class Settings(BaseSettings):
        """Settings de entorno (carga desde .env y variables de entorno)."""
        model_config = SettingsConfigDict(
            env_file=".env",
            env_file_encoding="utf-8",
            env_prefix="AEGIS_",
            extra="ignore",
        )

        # Base de datos
        database_url: str | None = None  # postgresql://... para Neon
        database_pool_size: int = 5

        # Paths
        data_dir: Path = Path("datos")

        # Log
        log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
        log_json: bool = False

        # Seguridad
        api_key: str | None = None  # Para proteger API en producción

        # Configuración del sistema (se sobreescribe con config.json)
        sistema: ConfiguracionSistema = ConfiguracionSistema()

else:
    # Fallback minimalista sin pydantic_settings
    class Settings:
        """Settings fallback sin pydantic-settings (solo defaults)."""
        def __init__(self, **kwargs):
            self.database_url = kwargs.get("database_url")
            self.database_pool_size = kwargs.get("database_pool_size", 5)
            self.data_dir = kwargs.get("data_dir", Path("datos"))
            self.log_level = kwargs.get("log_level", "INFO")
            self.log_json = kwargs.get("log_json", False)
            self.api_key = kwargs.get("api_key")
            self.sistema = kwargs.get("sistema", ConfiguracionSistema())

# Instancia global de settings (se inicializa en main/instalar)
settings: Settings | None = None


def get_settings() -> Settings:
    """Obtiene la instancia global de settings (inicializa si necesario)."""
    global settings
    if settings is None:
        settings = Settings()
    return settings


def init_settings(**kwargs) -> Settings:
    """Inicializa settings global con overrides (útil para tests)."""
    global settings
    settings = Settings(**kwargs)
    return settings