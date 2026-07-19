import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Request, status
from fastapi.responses import JSONResponse

from productpilot.domain import ProjectCreate, ProjectRecord, ReviewCreate, RunRecord
from productpilot.repository import SqliteRepository
from productpilot.service import ConflictError, NotFoundError, ProductPilotService


def get_service(request: Request) -> ProductPilotService:
    return request.app.state.service


ServiceDependency = Annotated[ProductPilotService, Depends(get_service)]


def create_app(database_path: str | Path) -> FastAPI:
    repository = SqliteRepository(database_path)
    repository.initialize()
    service = ProductPilotService(repository)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        application.state.service = service
        yield
        repository.close()

    application = FastAPI(
        title="MINISO ProductPilot",
        version="0.1.0",
        lifespan=lifespan,
    )
    projects_router = APIRouter(prefix="/projects", tags=["projects"])
    runs_router = APIRouter(prefix="/runs", tags=["runs"])

    @application.exception_handler(NotFoundError)
    async def not_found_handler(_: Request, exc: NotFoundError) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": str(exc)})

    @application.exception_handler(ConflictError)
    async def conflict_handler(_: Request, exc: ConflictError) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"detail": str(exc)})

    @projects_router.post("", response_model=ProjectRecord, status_code=status.HTTP_201_CREATED)
    def create_project(command: ProjectCreate, service: ServiceDependency) -> ProjectRecord:
        return service.create_project(command)

    @projects_router.post("/{project_id}/runs", response_model=RunRecord, status_code=status.HTTP_202_ACCEPTED)
    def start_run(project_id: UUID, service: ServiceDependency) -> RunRecord:
        return service.start_run(project_id)

    @runs_router.get("/{run_id}", response_model=RunRecord)
    def get_run(run_id: UUID, service: ServiceDependency) -> RunRecord:
        return service.get_run(run_id)

    @runs_router.post("/{run_id}/reviews/{gate}", response_model=RunRecord)
    def review_run(
        run_id: UUID,
        gate: str,
        command: ReviewCreate,
        service: ServiceDependency,
    ) -> RunRecord:
        return service.review(run_id, gate, command)

    application.include_router(projects_router)
    application.include_router(runs_router)
    return application


app = create_app(Path(os.getenv("PRODUCTPILOT_DB", "productpilot.db")))
