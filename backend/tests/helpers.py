from sqlmodel import Session, select

from app.api.errors import add_errors
from app.main import app
from app.mcp.server import http_app
from app.models import User
from app.services.auth import user_from_token


class Shopper:
    """An eval user and short names for the calls the tests make most."""

    def __init__(self, client, session: Session, city="Bengaluru", **profile):
        body = {"diet": "nonveg", "city": city} | profile
        self.token = client.post("/api/eval/token", json=body).json()["token"]
        self.headers = {"Authorization": f"Bearer {self.token}"}
        self.client = client
        self.session = session

    @property
    def user(self) -> User:
        return user_from_token(self.session, self.token)

    def call(self, method, path, **kwargs):
        return self.client.request(method, f"/api{path}", headers=self.headers, **kwargs)

    def search(self, **params):
        return self.call("GET", "/search", params=params).json()

    def add(self, dish_id, quantity=1):
        body = {"dish_id": dish_id, "quantity": quantity}
        return self.call("POST", "/cart/items", json=body)

    def cart(self):
        return self.call("GET", "/cart").json()

    def preview(self):
        return self.call("POST", "/orders/preview")

    def place(self, confirmation_id):
        return self.call("POST", "/orders", json={"confirmation_id": confirmation_id})

    def order(self, dish_id="D0001"):
        self.add(dish_id)
        response = self.place(self.preview().json()["confirmation_id"])
        assert response.status_code == 201, response.text
        return response.json()


def startable_app():
    """The app, ready to start. An MCP session manager runs only once, so each start needs a new
    one. A real server starts once per process, and never needs this."""
    app.routes[-1].app = http_app()
    add_errors(app, app.routes[-1].app)
    return app


def fails(response, code, status=409):
    assert (response.status_code, response.json()["code"]) == (status, code), response.text
    return True


def ids_in(session, model, **where):
    return session.exec(select(model.id).filter_by(**where).order_by(model.id)).all()
