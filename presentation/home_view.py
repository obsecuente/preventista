import flet as ft
from presentation.history_view import build_history_view


def get_home_view(page: ft.Page, viewmodel):
    """Compatibilidad con rutas heredadas: envuelve la vista financiera e historial diario."""
    ctrl, _ = build_history_view(page, viewmodel)
    return ft.View(
        route="/",
        appbar=ft.AppBar(title=ft.Text("Historial y Finanzas"), bgcolor=ft.Colors.BLUE_800, color=ft.Colors.WHITE),
        padding=0,
        controls=[ctrl],
    )
