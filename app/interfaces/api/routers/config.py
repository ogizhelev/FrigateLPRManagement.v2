"""Config router — admin; hot-reloads the live singletons. Secrets write-only."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.container import Container
from app.domain.models.config import EsphomeConfig, FrigateConfig, MqttConfig
from app.domain.values.tuning import CameraFilter
from app.interfaces.api.deps import RequireAdmin, get_container
from app.interfaces.api.schemas import (
    EsphomeConfigIn,
    EsphomeConfigOut,
    FrigateConfigIn,
    FrigateConfigOut,
    MqttConfigIn,
    MqttConfigOut,
)

router = APIRouter(prefix="/config", tags=["config"])


@router.get("/mqtt", response_model=MqttConfigOut)
async def get_mqtt(
    user: RequireAdmin, container: Annotated[Container, Depends(get_container)]
) -> MqttConfigOut:
    async with container.uow_factory() as uow:
        c = await uow.config.get_mqtt()
    return MqttConfigOut(
        enabled=c.enabled,
        host=c.host,
        port=c.port,
        username=c.username,
        password_configured=c.password_configured,
        client_id=c.client_id,
        tls_enabled=c.tls_enabled,
    )


@router.put("/mqtt", response_model=MqttConfigOut)
async def put_mqtt(
    body: MqttConfigIn,
    user: RequireAdmin,
    container: Annotated[Container, Depends(get_container)],
) -> MqttConfigOut:
    async with container.uow_factory() as uow:
        await uow.config.set_mqtt(
            MqttConfig(
                enabled=body.enabled,
                host=body.host,
                port=body.port,
                username=body.username,
                password=body.password,
                client_id=body.client_id,
                tls_enabled=body.tls_enabled,
                tls_ca_cert=body.tls_ca_cert,
                tls_insecure=body.tls_insecure,
            )
        )
    await container.reload_mqtt()
    return await get_mqtt(user, container)


@router.get("/frigate", response_model=FrigateConfigOut)
async def get_frigate(
    user: RequireAdmin, container: Annotated[Container, Depends(get_container)]
) -> FrigateConfigOut:
    async with container.uow_factory() as uow:
        c = await uow.config.get_frigate()
    return FrigateConfigOut(
        recognition_topic=c.recognition_topic,
        frigate_base_url=c.frigate_base_url,
        cameras=[{"name": cam.name, "min_score": cam.min_score} for cam in c.cameras],
        global_min_score=c.global_min_score,
    )


@router.put("/frigate", response_model=FrigateConfigOut)
async def put_frigate(
    body: FrigateConfigIn,
    user: RequireAdmin,
    container: Annotated[Container, Depends(get_container)],
) -> FrigateConfigOut:
    async with container.uow_factory() as uow:
        await uow.config.set_frigate(
            FrigateConfig(
                recognition_topic=body.recognition_topic,
                frigate_base_url=body.frigate_base_url,
                cameras=tuple(
                    CameraFilter(name=cam.name, min_score=cam.min_score) for cam in body.cameras
                ),
                global_min_score=body.global_min_score,
            )
        )
    await container.reload_frigate()
    return await get_frigate(user, container)


@router.get("/esphome", response_model=EsphomeConfigOut)
async def get_esphome(
    user: RequireAdmin, container: Annotated[Container, Depends(get_container)]
) -> EsphomeConfigOut:
    async with container.uow_factory() as uow:
        c = await uow.config.get_esphome()
    return EsphomeConfigOut(
        host=c.host,
        port=c.port,
        api_key_configured=c.api_key_configured,
        device_name=c.device_name,
        cover_entity_key=c.cover_entity_key,
    )


@router.put("/esphome", response_model=EsphomeConfigOut)
async def put_esphome(
    body: EsphomeConfigIn,
    user: RequireAdmin,
    container: Annotated[Container, Depends(get_container)],
) -> EsphomeConfigOut:
    async with container.uow_factory() as uow:
        await uow.config.set_esphome(
            EsphomeConfig(
                host=body.host,
                port=body.port,
                api_key=body.api_key,
                device_name=body.device_name,
                cover_entity_key=body.cover_entity_key,
            )
        )
    await container.reload_esphome()
    return await get_esphome(user, container)
