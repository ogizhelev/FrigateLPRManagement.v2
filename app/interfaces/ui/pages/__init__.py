"""NiceGUI UI — Python-only pages mounted on the FastAPI app.

Auth state lives in NiceGUI's server-side per-user storage (``app.storage.user``)
keyed by a signed httpOnly cookie — no credential is stored in the browser
(v1 localStorage gap closed). Pages call domain services from the Container;
they never import infrastructure.
"""

from __future__ import annotations

from nicegui import app, ui

from app.container import Container
from app.domain.models.plate import PlateUpdate
from app.domain.models.user import User
from app.domain.values.enums import Role
from app.domain.values.results import AuthenticationError, DomainError
from app.interfaces.ui.pages.settings import register_settings_page


def _container() -> Container:
    # nicegui.app is NiceGUI's own internal App, not the FastAPI app whose lifespan
    # sets state.container.  Import the module lazily — by call-time it is fully
    # initialised in sys.modules, so there is no circular-import issue.
    import app.main as _main  # noqa: PLC0415

    return _main.app.state.container  # type: ignore[no-any-return]


async def _current_user() -> User | None:
    uid = app.storage.user.get("uid")
    if not uid:
        return None
    user = await _container().auth.load_user(int(uid))
    if user is None or not user.is_active:
        app.storage.user.clear()
        return None
    return user


async def _guard(required: Role = Role.VIEWER) -> User | None:
    user = await _current_user()
    if user is None:
        ui.navigate.to("/login")
        return None
    if app.storage.user.get("must_change"):
        ui.navigate.to("/change-password")
        return None
    if not user.role.satisfies(required):
        ui.notify("Not authorized", type="negative")
        ui.navigate.to("/")
        return None
    return user


def _layout(title: str, user: User) -> None:
    with ui.header().classes("items-center justify-between"):
        ui.label(f"Frigate LPR — {title}").classes("text-lg font-bold")
        with ui.row().classes("items-center gap-2"):
            ui.button("Dashboard", on_click=lambda: ui.navigate.to("/")).props("flat color=white")
            ui.button("Plates", on_click=lambda: ui.navigate.to("/plates")).props(
                "flat color=white"
            )
            ui.button("History", on_click=lambda: ui.navigate.to("/history")).props(
                "flat color=white"
            )
            ui.button("Garage", on_click=lambda: ui.navigate.to("/garage")).props(
                "flat color=white"
            )
            if user.role is Role.ADMIN:
                ui.button("Settings", on_click=lambda: ui.navigate.to("/settings")).props(
                    "flat color=white"
                )
            ui.button("Logout", on_click=_logout).props("flat color=white")


def _logout() -> None:
    app.storage.user.clear()
    ui.navigate.to("/login")


def register_pages() -> None:
    @ui.page("/login")
    async def login_page() -> None:
        if await _current_user() is not None:
            ui.navigate.to("/")
            return
        with ui.card().classes("absolute-center w-96"):
            ui.label("Sign in").classes("text-xl font-bold")
            email = ui.input("Email").classes("w-full")
            password = ui.input("Password", password=True, password_toggle_button=True).classes(
                "w-full"
            )

            async def do_login() -> None:
                container = _container()
                # Rate-limit the UI login path too (v1-review C5) — per-browser + per-account.
                s = container.settings
                client_key = str(app.storage.browser.get("id", "ui"))
                allowed = await container.rate_limiter.allow(
                    f"login:ui:{client_key}", s.rate_limit_login_per_minute, 60
                ) and await container.rate_limiter.allow(
                    f"login:acct:{email.value.strip().lower()}", s.rate_limit_login_per_minute, 60
                )
                if not allowed:
                    ui.notify("Too many login attempts — try again shortly", type="negative")
                    return
                try:
                    user = await container.auth.authenticate(email.value, password.value)
                except AuthenticationError:
                    ui.notify("Invalid credentials", type="negative")
                    return
                app.storage.user.update(
                    {
                        "uid": user.id,
                        "role": user.role.value,
                        "must_change": user.must_change_password,
                    }
                )
                ui.navigate.to("/change-password" if user.must_change_password else "/")

            ui.button("Sign in", on_click=do_login).classes("w-full")

    @ui.page("/change-password")
    async def change_password_page() -> None:
        user = await _current_user()
        if user is None:
            ui.navigate.to("/login")
            return
        with ui.card().classes("absolute-center w-96"):
            ui.label("Set a new password").classes("text-xl font-bold")
            pw = ui.input("New password", password=True).classes("w-full")

            async def do_change() -> None:
                try:
                    await _container().auth.change_password(user.id, pw.value)
                except DomainError as exc:
                    ui.notify(str(exc), type="negative")
                    return
                app.storage.user["must_change"] = False
                ui.notify("Password updated", type="positive")
                ui.navigate.to("/")

            ui.button("Update", on_click=do_change).classes("w-full")

    @ui.page("/")
    async def dashboard_page() -> None:
        user = await _guard()
        if user is None:
            return
        _layout("Dashboard", user)
        container = _container()
        with ui.row().classes("w-full gap-4"):
            with ui.card():
                ui.label("Garage").classes("font-bold")
                status = ui.label("…")

                async def refresh_status() -> None:
                    s = await container.garage.get_status()  # type: ignore[union-attr]
                    status.text = (
                        f"{s.state.value} ({s.position}%)" if s.configured else "not configured"
                    )

                if user.role.satisfies(Role.OPERATOR):
                    ui.button("Open", on_click=lambda: _garage_open(container)).props(
                        "color=positive"
                    )
                    ui.button("Close", on_click=lambda: _garage_close(container)).props(
                        "color=negative"
                    )
                ui.timer(3.0, refresh_status)
            with ui.card().classes("grow"):
                ui.label("Recent recognitions").classes("font-bold")
                recent = ui.column()

                async def refresh_recent() -> None:
                    rows = await container.recognitions.list(user, limit=10)
                    recent.clear()
                    with recent:
                        for r in rows:
                            ui.label(
                                f"{r.recognized_at:%H:%M:%S} · {r.plate_number} · {r.camera}"
                                f" · {r.garage_action_status or '—'}"
                            )

                ui.timer(5.0, refresh_recent)

    @ui.page("/plates")
    async def plates_page() -> None:
        user = await _guard()
        if user is None:
            return
        _layout("Plates", user)
        container = _container()
        table = ui.table(
            columns=[
                {
                    "name": "plate_number",
                    "label": "Plate",
                    "field": "plate_number",
                    "sortable": True,
                },
                {"name": "owner_name", "label": "Owner", "field": "owner_name", "sortable": True},
                {"name": "enabled", "label": "Enabled", "field": "enabled", "sortable": True},
                {"name": "actions", "label": "", "field": "actions", "align": "right"},
            ],
            rows=[],
            row_key="id",
        ).classes("w-full")

        # Render edit/delete buttons in each row via a Quasar slot.
        if user.role.satisfies(Role.OPERATOR):
            table.add_slot(
                "body-cell-actions",
                r"""
                <q-td key="actions" :props="props">
                  <q-btn icon="edit" flat dense size="sm"
                         @click="$parent.$emit('edit', props.row)" />
                  <q-btn icon="delete" flat dense size="sm" color="negative"
                         @click="$parent.$emit('delete', props.row)" />
                </q-td>
                """,
            )

        async def refresh() -> None:
            plates = await container.plates.list(user, limit=200)
            table.rows = [
                {
                    "id": p.id,
                    "plate_number": p.plate_number,
                    "owner_name": p.owner_name,
                    "apartment": p.apartment or "",
                    "building": p.building or "",
                    "enabled": p.enabled,
                    "allowed_labels": ", ".join(p.allowed_labels),
                }
                for p in plates
            ]
            table.update()

        async def add_plate() -> None:
            with ui.dialog() as dialog, ui.card().classes("w-96 gap-4"):
                ui.label("Add Plate").classes("text-lg font-bold")
                number = ui.input("Plate number").classes("w-full")
                owner = ui.input("Owner name").classes("w-full")
                apartment = ui.input("Apartment").classes("w-full")
                building = ui.input("Building").classes("w-full")
                new_enabled = ui.switch("Enabled", value=True)
                labels = ui.input("Allowed labels (comma-separated)").classes("w-full")

                async def save() -> None:
                    try:
                        await container.plates.create(
                            user,
                            plate_number=number.value,
                            owner_name=owner.value,
                            apartment=apartment.value.strip() or None,
                            building=building.value.strip() or None,
                            enabled=bool(new_enabled.value),
                            allowed_labels=tuple(
                                x.strip() for x in labels.value.split(",") if x.strip()
                            ),
                        )
                    except DomainError as exc:
                        ui.notify(str(exc), type="negative")
                        return
                    dialog.close()
                    await refresh()

                with ui.row().classes("justify-end w-full"):
                    ui.button("Cancel", on_click=dialog.close).props("flat")
                    ui.button("Save", on_click=save).props("color=primary")
            dialog.open()

        async def handle_edit(e: object) -> None:
            row: dict[str, object] = getattr(e, "args", {})
            plate_id = int(str(row.get("id", 0)))
            with ui.dialog() as dialog, ui.card().classes("w-96 gap-4"):
                ui.label("Edit Plate").classes("text-lg font-bold")
                edit_number = ui.input(
                    "Plate number", value=str(row.get("plate_number", ""))
                ).classes("w-full")
                edit_owner = ui.input("Owner name", value=str(row.get("owner_name", ""))).classes(
                    "w-full"
                )
                edit_apt = ui.input("Apartment", value=str(row.get("apartment", ""))).classes(
                    "w-full"
                )
                edit_bldg = ui.input("Building", value=str(row.get("building", ""))).classes(
                    "w-full"
                )
                edit_enabled = ui.switch("Enabled", value=bool(row.get("enabled", True)))
                edit_labels = ui.input(
                    "Allowed labels (comma-separated)",
                    value=str(row.get("allowed_labels", "")),
                ).classes("w-full")

                async def save_edit(pid: int = plate_id) -> None:
                    try:
                        await container.plates.update(
                            user,
                            pid,
                            PlateUpdate(
                                plate_number=edit_number.value.strip() or None,
                                owner_name=edit_owner.value.strip(),
                                apartment=edit_apt.value.strip() or None,
                                building=edit_bldg.value.strip() or None,
                                enabled=bool(edit_enabled.value),
                                allowed_labels=tuple(
                                    x.strip() for x in edit_labels.value.split(",") if x.strip()
                                ),
                            ),
                        )
                    except DomainError as exc:
                        ui.notify(str(exc), type="negative")
                        return
                    dialog.close()
                    await refresh()

                with ui.row().classes("justify-end w-full"):
                    ui.button("Cancel", on_click=dialog.close).props("flat")
                    ui.button("Save", on_click=save_edit).props("color=primary")
            dialog.open()

        async def handle_delete(e: object) -> None:
            row: dict[str, object] = getattr(e, "args", {})
            plate_id = int(str(row.get("id", 0)))
            plate_number = str(row.get("plate_number", ""))
            with ui.dialog() as dialog, ui.card().classes("gap-4"):
                ui.label(f'Delete "{plate_number}"?').classes("font-bold")
                ui.label("This cannot be undone.").classes("text-sm text-gray-500")

                async def confirm_delete(pid: int = plate_id) -> None:
                    try:
                        await container.plates.delete(user, pid)
                    except DomainError as exc:
                        ui.notify(str(exc), type="negative")
                        dialog.close()
                        return
                    dialog.close()
                    await refresh()

                with ui.row().classes("justify-end w-full"):
                    ui.button("Cancel", on_click=dialog.close).props("flat")
                    ui.button("Delete", on_click=confirm_delete).props("color=negative")
            dialog.open()

        if user.role.satisfies(Role.OPERATOR):
            table.on("edit", handle_edit)
            table.on("delete", handle_delete)
            ui.button("Add plate", on_click=add_plate).props("color=primary")
        await refresh()

    @ui.page("/history")
    async def history_page() -> None:
        user = await _guard()
        if user is None:
            return
        _layout("History", user)
        container = _container()
        total = await container.recognitions.count(user)
        ui.label(f"{total} recognitions")
        rows = await container.recognitions.list(user, limit=100)
        with ui.column().classes("w-full"):
            for r in rows:
                with ui.row().classes("items-center gap-4"):
                    if r.snapshot_id:
                        ui.image(f"/api/v1/recognitions/{r.id}/snapshot").classes("w-24 h-16")
                    ui.label(
                        f"{r.recognized_at:%Y-%m-%d %H:%M:%S} · {r.plate_number} · {r.camera}"
                        f" · {r.garage_action_status or '—'}"
                    )

    @ui.page("/garage")
    async def garage_page() -> None:
        user = await _guard()
        if user is None:
            return
        _layout("Garage", user)
        container = _container()
        state = ui.label("…").classes("text-2xl")

        async def refresh() -> None:
            s = await container.garage.get_status()  # type: ignore[union-attr]
            state.text = (
                f"{s.state.value} · {s.position}%" if s.configured else "device not configured"
            )

        if user.role.satisfies(Role.OPERATOR):
            with ui.row():
                ui.button("Open", on_click=lambda: _garage_open(container)).props("color=positive")
                ui.button("Close", on_click=lambda: _garage_close(container)).props(
                    "color=negative"
                )
        ui.timer(2.0, refresh)

    register_settings_page(_layout)


async def _garage_open(container: Container) -> None:
    result = await container.garage.manual_open()  # type: ignore[union-attr]
    ui.notify(f"Open: {result.status.value}", type="info")


async def _garage_close(container: Container) -> None:
    result = await container.garage.manual_close()  # type: ignore[union-attr]
    ui.notify(f"Close: {result.status.value}", type="info")
