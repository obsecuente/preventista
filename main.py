import flet as ft
from data.database import init_db
from data.client_repository import ClientRepository
from presentation.viewmodel import PreventaViewModel
from presentation.home_view import get_home_view
from presentation.day_view import get_day_view

def main(page: ft.Page):
    page.title = "App Preventa"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.window.width = 400
    page.window.height = 800
    page.scroll = ft.ScrollMode.HIDDEN
    
    init_db()
    repo = ClientRepository()
    viewmodel = PreventaViewModel(repo)

    def route_change(route):
        page.views.clear()
        page.views.append(get_home_view(page, viewmodel))
        
        if page.route.startswith("/day/"):
            dia = page.route.split("/")[-1]
            page.views.append(get_day_view(page, dia, viewmodel))
            
        page.update()

    def view_pop(view):
        page.views.pop()
        top_view = page.views[-1]
        page.go(top_view.route)

    page.on_route_change = route_change
    page.on_view_pop = view_pop
    
    page.go(page.route)

if __name__ == "__main__":
    ft.app(target=main)
