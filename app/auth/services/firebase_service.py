import firebase_admin
from firebase_admin import credentials
from loguru import logger
from app.core.config import settings

def initialize_firebase():
    """Inicializa la conexión con Firebase utilizando credenciales desde un archivo JSON especificado en la variable de entorno FIREBASE_CREDENTIALS_PATH."""
    if not firebase_admin._apps:
        cred_path = settings.FIREBASE_CREDENTIALS_PATH
        if cred_path:
            cred = credentials.Certificate(cred_path)
            firebase_admin.initialize_app(cred)
            logger.info("Credenciales de Firebase cargadas correctamente.")
        else:
            firebase_admin.initialize_app()
            logger.info("Inicialización de Firebase sin credenciales específicadas.")