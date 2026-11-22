import os

from dotenv import load_dotenv

from app.registrar_client import RegistrarClient

load_dotenv()
url = os.environ["REGISTRAR_BASE_URL"]
key = os.environ["REGISTRAR_API_KEY"]

good = RegistrarClient(url, key)
wrong_key = RegistrarClient(url, "wrong-key")


def attempt(label, action):
    try:
        action()
        print(f"{label}: OK")
    except Exception as e:
        print(f"{label}: {type(e).__name__}")


attempt("wrong key", lambda: wrong_key.fetch_page())
attempt("bad paging (size 99)", lambda: good.fetch_page(1, 99))
for i in range(1, 13):
    attempt(f"normal call {i}", lambda: good.fetch_page(1, 5))


attempt("unknown student", lambda: good.get_student("2099-00000"))
attempt("malformed ID", lambda: good.get_student("abc"))