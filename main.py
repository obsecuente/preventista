import asyncio
import flet as ft
import traceback


def main(page: ft.Page):
    try:
        from data.database import init_db
        from data.client_repository import ClientRepository
        from presentation.viewmodel import PreventaViewModel
        from presentation.day_view import build_day_view, check_shared_pdfs
        from presentation.history_view import build_history_view
        from presentation.cc_view import build_cc_view
        from presentation.updater import build_system_view, APP_VERSION
        from presentation.helpers import get_active_input, set_active_input, focus_input_async, unfocus_active_input

        page.title = f"App Preventa v{APP_VERSION}"
        page.theme_mode = ft.ThemeMode.LIGHT
        page.padding = 0
        page.bgcolor = ft.Colors.GREY_50

        try:
            page.window.width = 410
            page.window.height = 820
        except Exception:
            pass

        init_db()
        repo = ClientRepository()
        viewmodel = PreventaViewModel(repo)

        # Pre-registrar FilePicker al inicio para que Android lo tenga montado antes del primer toque
        if not isinstance(getattr(page, "data", None), dict):
            page.data = {}
        pdf_picker = ft.FilePicker()
        page.data["pdf_picker"] = pdf_picker
        if hasattr(page, "services") and pdf_picker not in page.services:
            page.services.append(pdf_picker)

        tabs_titles = [
            f"Ruta · {viewmodel.dia_actual}",
            "Historial y Finanzas",
            "Cuentas Corrientes",
            f"Sistema · v{APP_VERSION}",
        ]

        state = {"tab_idx": 0}
        title_txt = ft.Text(tabs_titles[0], weight=ft.FontWeight.BOLD)

        def sync_active_tab_title():
            if state["tab_idx"] == 0:
                title_txt.value = f"Ruta · {viewmodel.dia_actual}"
            else:
                title_txt.value = tabs_titles[state["tab_idx"]]

        # Suscribir la actualización del título ANTES de build_day_view para que
        # el título cambie en el mismo frame que la ruta.
        viewmodel.suscribir(sync_active_tab_title)

        ruta_ctrl, refresh_ruta = build_day_view(page, viewmodel)
        hist_ctrl, refresh_hist = build_history_view(page, viewmodel)
        cc_ctrl, refresh_cc = build_cc_view(page, viewmodel)
        sys_ctrl, refresh_sys = build_system_view(page, viewmodel)

        tabs_controls = [ruta_ctrl, hist_ctrl, cc_ctrl, sys_ctrl]
        tabs_refreshes = [refresh_ruta, refresh_hist, refresh_cc, refresh_sys]

        body_container = ft.Container(
            expand=True,
            content=tabs_controls[0],
        )

        def on_vm_change():
            sync_active_tab_title()
            idx = state["tab_idx"]
            if idx != 0:
                tabs_refreshes[idx]()
            try:
                page.update()
            except Exception:
                pass

        viewmodel.suscribir(on_vm_change)

        def on_nav_change(e):
            try:
                idx = int(e.control.selected_index)
            except Exception:
                idx = int(e.data or 0)

            set_active_input(page, None)
            state["tab_idx"] = idx
            body_container.content = tabs_controls[idx]
            sync_active_tab_title()
            tabs_refreshes[idx]()
            page.update()

        nav_bar = ft.NavigationBar(
            selected_index=0,
            bgcolor=ft.Colors.WHITE,
            indicator_color=ft.Colors.BLUE_100,
            on_change=on_nav_change,
            destinations=[
                ft.NavigationBarDestination(
                    icon=ft.Icons.ROUTE,
                    label="Ruta",
                ),
                ft.NavigationBarDestination(
                    icon=ft.Icons.HISTORY,
                    label="Historial",
                ),
                ft.NavigationBarDestination(
                    icon=ft.Icons.ACCOUNT_BALANCE_WALLET,
                    label="Cta. Cte.",
                ),
                ft.NavigationBarDestination(
                    icon=ft.Icons.SETTINGS,
                    label="Sistema",
                ),
            ],
        )

        appbar = ft.AppBar(
            title=title_txt,
            bgcolor=ft.Colors.BLUE_800,
            color=ft.Colors.WHITE,
            actions=[
                ft.IconButton(
                    ft.Icons.REFRESH,
                    tooltip="Actualizar vista",
                    icon_color=ft.Colors.WHITE,
                    on_click=lambda e: tabs_refreshes[state["tab_idx"]](),
                ),
            ],
        )

        async def _delayed_shared_pdf_check():
            for delay in (0.25, 0.80, 1.60):
                try:
                    await asyncio.sleep(delay)
                    check_shared_pdfs(page, viewmodel)
                except Exception:
                    pass

        def on_lifecycle(e):
            try:
                state_val = getattr(e.state, "value", str(e.state)).lower()
                if state_val in ("pause", "inactive", "hide"):
                    unfocus_active_input(page)
                elif state_val in ("resume", "show", "restart"):
                    check_shared_pdfs(page, viewmodel)
                    try:
                        asyncio.get_running_loop()
                        asyncio.create_task(_delayed_shared_pdf_check())
                    except RuntimeError:
                        pass
                    active = get_active_input(page)
                    if active is not None:
                        focus_input_async(page, active, force_reopen=True)
            except Exception:
                pass

        page.on_app_lifecycle_state_change = on_lifecycle

        page.views.clear()
        page.views.append(
            ft.View(
                route="/",
                appbar=appbar,
                navigation_bar=nav_bar,
                padding=0,
                bgcolor=ft.Colors.GREY_50,
                controls=[body_container],
            )
        )
        page.update()
        check_shared_pdfs(page, viewmodel)

    except Exception:
        page.views.clear()
        page.views.append(
            ft.View(
                controls=[ft.Text(f"CRITICAL STARTUP ERROR:\n{traceback.format_exc()}", color="red")],
                route="/",
                scroll=ft.ScrollMode.AUTO,
            )
        )
        page.update()


if __name__ == "__main__":
    ft.run(main)
