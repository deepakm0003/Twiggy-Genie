from typing import Literal
from pydantic import BaseModel, Field, ConfigDict, field_validator

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
CITIES = {
    "Bengaluru": (12.9716, 77.5946), "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090), "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707), "Pune": (18.5204, 73.8567)
}
ALLERGEN_ALIASES = {
    "peanuts": "peanut", "groundnut": "peanut", "groundnuts": "peanut",
    "milk": "dairy", "lactose": "dairy", "eggs": "egg", "wheat": "gluten",
    "nuts": "tree_nut", "tree nuts": "tree_nut", "tree-nut": "tree_nut",
    "tree_nuts": "tree_nut", "shell fish": "shellfish", "shrimp": "shellfish",
    "prawn": "shellfish", "prawns": "shellfish", "soya": "soy",
}
KNOWN_ALLERGENS = {"peanut", "dairy", "egg", "gluten", "tree_nut", "shellfish", "soy"}
def normalize_allergen(value: str) -> str:
    v = value.strip().lower()
    return ALLERGEN_ALIASES.get(v, v)

class Profile(BaseModel):
    diet: Diet = "veg"
    allergens: list[str] = Field(default_factory=list, max_length=30)
    city: str = "Bengaluru"
    budget: int = Field(default=500, ge=1, le=100000)
    address: str = Field(default="", max_length=300)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    @field_validator("city")
    @classmethod
    def city_known(cls, v):
        v = v.strip()
        v = {"bangalore":"Bengaluru","new delhi":"Delhi","bombay":"Mumbai","madras":"Chennai"}.get(v.lower(),v.title())
        if v not in CITIES: raise ValueError("Unsupported city")
        return v
    @field_validator("allergens")
    @classmethod
    def allergens_valid(cls, values):
        values = sorted(set(normalize_allergen(x) for x in values if x.strip()))
        if any(v not in KNOWN_ALLERGENS for v in values):
            raise ValueError("Unknown allergen; supported: " + ", ".join(sorted(KNOWN_ALLERGENS)))
        return values

class Signup(BaseModel):
    email: str = Field(min_length=5, max_length=120)
    password: str = Field(min_length=8, max_length=128)
    profile: Profile = Field(default_factory=Profile)

class Login(BaseModel):
    email: str = Field(max_length=120)
    password: str = Field(max_length=128)

class Dish(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    eta_minutes: int
    restaurant_name: str
    safe: bool
    safety_reasons: list[str] = Field(default_factory=list)

class Restaurant(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool
    open_hours: str
    price_band: int
    distance_km: float
    eta_minutes: int | None = None
    matching_dishes: list[Dish] = Field(default_factory=list)

class SearchResult(BaseModel):
    restaurants: list[Restaurant]
    total: int
    message: str = ""
    dishes: list[Dish] = Field(default_factory=list)

class MenuResult(BaseModel):
    restaurant: Restaurant | None = None
    dishes: list[Dish] = Field(default_factory=list)
    error: str | None = None

class CartItem(BaseModel):
    dish_id: str
    name: str
    restaurant_id: str
    restaurant_name: str
    price: int
    quantity: int
    subtotal: int
    eta_minutes: int
    allergens: list[str]
    veg_type: str
    jain_friendly: bool

class Cart(BaseModel):
    items: list[CartItem] = Field(default_factory=list)
    total: int = 0
    item_count: int = 0
    currency: str = "INR"
    eta_minutes: int = 0
    version: int = 0
    budget: int
    over_budget: bool = False
    requires_high_value_confirmation: bool = False

class CartResult(BaseModel):
    ok: bool
    cart: Cart
    error: str | None = None
    message: str = ""

class PreviewResult(BaseModel):
    ok: bool
    cart: Cart
    confirmation_id: str | None = None
    expires_in_seconds: int | None = None
    requires_high_value_confirmation: bool = False
    requires_budget_confirmation: bool = False
    message: str = ""
    error: str | None = None

class Order(BaseModel):
    order_id: str
    status: str
    items: list[CartItem]
    total: int
    currency: str = "INR"
    eta_minutes: int
    created_at: float
    address: str
    city: str
    timeline: list[str]

class OrderResult(BaseModel):
    ok: bool
    order: Order | None = None
    error: str | None = None
    message: str = ""


class CartChange(BaseModel):
    dish_id: str
    quantity: int = Field(ge=0, le=50)
    action: Literal["add", "set", "remove"] = "add"
