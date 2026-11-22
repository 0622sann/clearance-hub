import os

from dotenv import load_dotenv

from app.registrar_client import RegistrarClient

load_dotenv()
client = RegistrarClient(os.environ["REGISTRAR_BASE_URL"], os.environ["REGISTRAR_API_KEY"])

students = client.fetch_all_students()
print(len(students), "students fetched")
print("Not ENROLLED:", [s["student_id"] for s in students if s["status"] != "ENROLLED"])