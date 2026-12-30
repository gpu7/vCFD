"""Application configuration loaded from environment variables."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class OpenFOAMMode(StrEnum):
    MOCK = "mock"
    DOCKER = "docker"
    NATIVE = "native"


class OpenFOAMRuntime(StrEnum):
    CPU = "cpu"
    GPU = "gpu"


def _blank_to_none(value: object) -> object:
    if isinstance(value, str) and not value.strip():
        return None
    return value


def clamp_job_timeout(requested: int | None, default: int) -> int:
    """Keep unsteady jobs bounded. None uses the server default."""
    if requested is None:
        return default
    return max(60, min(int(requested), 86400))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VCFD_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    cases_root: Path = Field(default=Path("./cases/workspace"))
    templates_root: Path = Field(default=Path("./cases/templates"))
    projects_root: Path = Field(default=Path("./cases/projects"))
    jobs_root: Path = Field(default=Path("./.vcfd/jobs"))
    # Client working files stay outside the repository. Dummy example only in git.
    client_cases_root: Path = Field(default=Path.home() / ".vcfd" / "clients")
    clients_config: Path = Field(default=Path.home() / ".vcfd" / "clients.json")
    public_demos_file: Path = Field(default=Path("./cases/public_demos.json"))
    openfoam_mode: OpenFOAMMode = OpenFOAMMode.MOCK
    openfoam_docker_image: str = "opencfd/openfoam-default:2506"
    # cpu is the voice AMI and local Docker. gpu is an x86_64 Nvidia host.
    # Example after the CUDA image is built: vcfd-openfoam-cuda:v2506.
    # Leave the image empty. Mac and the voice AMI stay on the CPU image.
    openfoam_runtime: OpenFOAMRuntime = OpenFOAMRuntime.CPU
    openfoam_gpu_image: str | None = None
    openfoam_docker_platform: str | None = None
    openfoam_gpus: str | None = None
    docker_extra_mounts: str | None = None
    openfoam_bashrc: str | None = None
    auth_token: str | None = None
    host: str = "0.0.0.0"
    port: int = 8000
    max_concurrent_jobs: int = 2
    default_job_timeout_sec: int = 3600
    # Per git/gh command during archive_case_results confirm. Slow pushes can
    # take tens of seconds; the default leaves room for a few minutes.
    archive_git_timeout_sec: int = 300
    # S3 ParaView export (optional). When set, export_for_paraview uploads the zip.
    s3_bucket: str | None = None
    s3_prefix: str = "paraview"
    s3_region: str | None = None
    s3_presign_expiry_sec: int = 86400  # 24h default
    # Mac only. When true, a successful export_for_paraview runs `open -a ParaView`.
    auto_open_paraview: bool = False

    # Optional override for headless FreeCAD. Empty uses PATH / Mac app discovery.
    freecad_cmd: str | None = None
    # Optional override for Gmsh. Empty uses the Python API, PATH, then Homebrew.
    gmsh_cmd: str | None = None
    # Optional override for the ParaView GUI binary used by visualize_case(mode="gui").
    paraview_cmd: str | None = None
    # Optional override for pvbatch used by visualize_case(mode="batch").
    pvbatch_cmd: str | None = None

    # Remote openfoam-gpu host. Connect only when the instance is already running.
    # These settings never launch, start, stop, or modify EC2.
    gpu_host: str | None = None
    gpu_user: str = "ubuntu"
    gpu_ssh_key: str | None = None
    gpu_remote_dir: str = "/home/ubuntu/vCFD/cases/workspace/remote_mcp"
    gpu_docker_image: str = "vcfd-openfoam-cuda:v2506"
    gpu_cpu_docker_image: str = "opencfd/openfoam-default:2506"
    # auto prefers the already-running openfoam-gpu host when it is configured
    # and reachable, then falls back to local CPU. Never launches EC2.
    default_solver_backend: str = "auto"
    # When true, backend="auto" starts on a reachable openfoam-gpu host without
    # an extra confirm round-trip. Explicit backend="gpu" still previews unless
    # confirm=true. Set false to restore preview-first confirmation for auto.
    gpu_auto_confirm: bool = True

    @field_validator("default_solver_backend")
    @classmethod
    def validate_default_solver_backend(cls, value: object) -> object:
        if not isinstance(value, str) or value.strip() not in {"auto", "gpu", "local"}:
            raise ValueError(
                "VCFD_DEFAULT_SOLVER_BACKEND must be 'auto', 'gpu', or 'local'."
            )
        return value.strip()

    @field_validator(
        "openfoam_gpu_image",
        "openfoam_docker_platform",
        "openfoam_gpus",
        "docker_extra_mounts",
        "freecad_cmd",
        "gmsh_cmd",
        "paraview_cmd",
        "pvbatch_cmd",
        "gpu_host",
        "gpu_ssh_key",
        mode="before",
    )
    @classmethod
    def blank_optional(cls, value: object) -> object:
        return _blank_to_none(value)

    def extra_mounts(self) -> list[str]:
        if not self.docker_extra_mounts:
            return []
        mounts = [part.strip() for part in self.docker_extra_mounts.split(",")]
        mounts = [part for part in mounts if part]
        bad = [part for part in mounts if part.count(":") < 1]
        if bad:
            raise ValueError(
                "VCFD_DOCKER_EXTRA_MOUNTS entries must look like host:container"
            )
        return mounts

    def resolve_openfoam_image(self) -> str:
        """Image FoamRunner will pass to docker run.

        The CPU image is the stock OpenFOAM image and has no CUDA.
        A GPU runtime must name a different image. The voice AMI stays on CPU.
        """
        if self.openfoam_runtime == OpenFOAMRuntime.GPU:
            if not self.openfoam_gpu_image:
                raise RuntimeError(
                    "VCFD_OPENFOAM_RUNTIME=gpu requires VCFD_OPENFOAM_GPU_IMAGE. "
                    "opencfd/openfoam-default:2506 is CPU-only. "
                    "Leave the voice AMI on runtime=cpu."
                )
            return self.openfoam_gpu_image
        return self.openfoam_docker_image

    def ensure_dirs(self) -> None:
        self.cases_root.mkdir(parents=True, exist_ok=True)
        self.jobs_root.mkdir(parents=True, exist_ok=True)
        if not self.templates_root.exists():
            # Allow missing templates only when using absolute custom roots in tests.
            pass


def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings
