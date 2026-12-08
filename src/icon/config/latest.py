from pathlib import Path
from typing import Any

from pydantic import BaseModel

__version__ = 3


class HealthCheckConfig(BaseModel):
    interval_seconds: float = 10.0


class DataConfiguration(BaseModel):
    results_dir: str = str(Path.cwd() / "output")
    h5_open_timeout_seconds: float = 30.0
    """How long to keep retrying an HDF5 result file that is locked by another
    process before giving up."""


class ExperimentLibraryConfig(BaseModel):
    module: str = "icon.server.data_access.pycrystal_experiment_library_client"
    client_class: str = "AsyncPyCrystalClient"
    client_args: dict[str, Any] = {}
    update_interval: int = 30


class InfluxDBv1Config(BaseModel):
    host: str = "localhost"
    port: int = 8087
    username: str = "admin"
    password: str = "admin"  # noqa: S105
    database: str = "testing"
    measurement: str = "Experiment Parameters"
    ssl: bool = False
    verify_ssl: bool = False
    headers: dict[str, str] = {}


class SQLiteConfig(BaseModel):
    file: str = str(Path.cwd() / "icon.db")


class DatabaseConfig(BaseModel):
    influxdbv1: InfluxDBv1Config = InfluxDBv1Config()
    sqlite: SQLiteConfig = SQLiteConfig()


class DateConfig(BaseModel):
    timezone: str = "Europe/Zurich"


class DevicesConfig(BaseModel):
    set_value_timeout_seconds: int = 300
    """Timeout for setting and verifying a device parameter during a scan."""


class PreProcessingConfig(BaseModel):
    workers: int = 2
    instruction_pool_size: int = 4
    """Number of data points whose hardware instructions a pre-processing worker
    generates concurrently, one experiment library process each."""


class ServerConfig(BaseModel):
    port: int = 8004
    host: str = "0.0.0.0"
    pre_processing: PreProcessingConfig = PreProcessingConfig()
    styles_dir: str | None = None
    """Directory with user styles for the web interface. Defaults to `styles` next
    to the configuration file."""


class DeviceConfig(BaseModel):
    controller_module: str
    controller_class: str
    args: dict[str, Any]
    enabled: bool = True


class HardwareConfig(BaseModel):
    devices: list[DeviceConfig] = []
    main_device_start_delay: float = 0.05


class ServiceConfig(BaseModel):
    version: int = __version__
    experiment_library: ExperimentLibraryConfig = ExperimentLibraryConfig()
    databases: DatabaseConfig = DatabaseConfig()
    date: DateConfig = DateConfig()
    devices: DevicesConfig = DevicesConfig()
    server: ServerConfig = ServerConfig()
    hardware: HardwareConfig = HardwareConfig()
    health_check: HealthCheckConfig = HealthCheckConfig()
    data: DataConfiguration = DataConfiguration()
