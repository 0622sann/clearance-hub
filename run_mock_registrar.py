import subprocess
import sys

from dotenv import load_dotenv

load_dotenv()  # reads your .env file and loads its values
subprocess.run([sys.executable, "mock_registrar/registrar_mock_api.py"])