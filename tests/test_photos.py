"""Item photos: validation, privacy (metadata stripped), replacement and serving."""

import io

import pytest
from PIL import Image
from werkzeug.datastructures import FileStorage

from app.errors import ValidationError

FORM = {"title": "Drill", "category": "Tools & DIY", "condition": "Good", "max_days": "3"}


def image_upload(size=(2400, 1800), fmt="PNG", with_gps=False, name="photo.png"):
    buf = io.BytesIO()
    img = Image.new("RGBA" if fmt == "PNG" else "RGB", size, (200, 80, 40, 255) if fmt == "PNG" else (200, 80, 40))
    if with_gps:
        exif = Image.Exif()
        exif[0x010F] = "PhoneMaker"                     # camera make
        exif[0x8825] = {1: "N", 2: (51.0, 30.0, 0.0)}   # GPS info
        img.save(buf, fmt, exif=exif)
    else:
        img.save(buf, fmt)
    buf.seek(0)
    return FileStorage(stream=buf, filename=name)


def stored_image(svc, item_id):
    photo_id = svc.items.get(item_id)["photo_id"]
    return Image.open(io.BytesIO(svc.items.photo(photo_id)))


def test_photo_is_resized_and_converted_to_jpeg(svc, users):
    item_id = svc.items.create(users["owner"], FORM, image_upload())
    img = stored_image(svc, item_id)
    assert img.format == "JPEG"
    assert max(img.size) <= 1280                      # 2400px original was shrunk


def test_location_metadata_is_removed(svc, users):
    item_id = svc.items.create(users["owner"], FORM, image_upload(fmt="JPEG", with_gps=True, name="p.jpg"))
    assert len(stored_image(svc, item_id).getexif()) == 0


def test_non_image_is_rejected_and_nothing_saved(svc, users):
    fake = FileStorage(stream=io.BytesIO(b"MZ\x90\x00 definitely not an image"), filename="virus.jpg")
    with pytest.raises(ValidationError, match="supported image"):
        svc.items.create(users["owner"], FORM, fake)
    assert svc.items.owned_by(users["owner"]) == []


def test_item_without_photo_is_fine(svc, users):
    item_id = svc.items.create(users["owner"], FORM, FileStorage(stream=io.BytesIO(b""), filename=""))
    assert svc.items.get(item_id)["photo_id"] is None


def test_replacing_and_removing_photo_deletes_old_one(svc, users):
    item_id = svc.items.create(users["owner"], FORM, image_upload())
    first = svc.items.get(item_id)["photo_id"]

    svc.items.update(item_id, users["owner"], FORM, image_upload(size=(300, 300)))
    second = svc.items.get(item_id)["photo_id"]
    assert second != first
    assert svc.items.photos.get(first) is None          # old photo gone from the DB

    svc.items.update(item_id, users["owner"], FORM, remove_photo=True)
    assert svc.items.get(item_id)["photo_id"] is None
    assert svc.items.photos.get(second) is None


def test_photo_is_served_over_http(client):
    client.post("/register", data={"name": "Olivia", "email": "o@test.dev", "password": "password123",
                                   "community": "A"})
    resp = client.post("/items/new", data={**FORM, "photo": (image_upload().stream, "drill.png")},
                       content_type="multipart/form-data")
    assert resp.status_code == 302
    page = client.get(resp.headers["Location"]).data.decode()
    src = page.split('src="/photos/')[1].split('"')[0]
    photo = client.get(f"/photos/{src}")
    assert photo.status_code == 200 and photo.headers["Content-Type"] == "image/jpeg"
    assert "immutable" in photo.headers["Cache-Control"]
    assert client.get("/photos/doesnotexist.jpg").status_code == 404
