"""Demo board: three Hyderabad relief hubs and three night shelters."""

HUBS = [
    {"hub_id": "H-1", "name": "Central Relief Hub (Nampally)", "lat": 17.3924, "lng": 78.4675, "available_qty": 20},
    {"hub_id": "H-2", "name": "North Depot (Secunderabad)", "lat": 17.4399, "lng": 78.4983, "available_qty": 15},
    {"hub_id": "H-3", "name": "South Depot (Charminar)", "lat": 17.3616, "lng": 78.4747, "available_qty": 25},
]

_SHELTERS = [
    ("S-1", "Old City Night Shelter", 17.3569, 78.4561, "CRITICAL", 10),
    ("S-2", "Railway Station Camp", 17.4337, 78.5016, "HIGH", 25),
    ("S-3", "Riverbank Relief Tent", 17.3785, 78.4870, "MEDIUM", 15),
]

SHELTERS = [
    {
        "shelter_id": sid,
        "name": name,
        "lat": lat,
        "lng": lng,
        "urgency": urgency,
        "needed_qty": need,
        "reserved_qty": 0,
        "open_need": need,
        "delivered_qty": 0,
    }
    for sid, name, lat, lng, urgency, need in _SHELTERS
]
