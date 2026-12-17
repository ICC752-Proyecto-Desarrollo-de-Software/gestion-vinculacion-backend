"""Servicio de integración con Firebase Admin SDK.
Provee funciones para inicializar la aplicación de Firebase, validar y
decodificar tokens de autenticación JWT y extraer la información básica
del usuario.
"""

import firebase_admin
from firebase_admin import auth, credentials
from firebase_admin.exceptions import FirebaseError
from loguru import logger

from app.core.config import settings


def initialize_firebase():
    """Inicializa la conexión con Firebase Admin SDK como instancia singleton.
    Verifica si ya existe una app inicializada. Si no existe, carga las
    credenciales de servicio desde FIREBASE_CREDENTIALS_PATH`.
    Raises:
        ValueError / FileNotFoundError: Si el archivo de credenciales indicado
            no existe o tiene un formato inválido.
    """
    if not firebase_admin._apps:
        cred_path = settings.FIREBASE_CREDENTIALS_PATH
        if cred_path:
            cred = credentials.Certificate(cred_path)
            firebase_admin.initialize_app(cred)
            logger.info("Credenciales de Firebase cargadas correctamente.")
        else:
            firebase_admin.initialize_app()
            logger.info("Inicialización de Firebase sin credenciales específicadas.")


def verify_firebase_token(token: str) -> dict | None:
    """Valida un ID token contra Firebase Authentication y comprueba su revocación.
    Verifica la firma, vigencia y estado de revocación del token JWT proporcionado
    por el cliente.
    Args:
        token (str): Token de identidad (JWT) provisto en la cabecera de autorización.
    Returns:
        dict | None: Diccionario con el payload decodificado del token si es válido;
            `None` si el token es inválido, ha expirado o fue revocado.
    Raises:
        RuntimeError: Si ocurre un fallo de infraestructura o comunicación con
            la API de Firebase (`FirebaseError`).
    """
    try:
        decoded_token = auth.verify_id_token(token, check_revoked=True)
        return decoded_token

    except (
        auth.InvalidIdTokenError,
        auth.ExpiredIdTokenError,
        auth.RevokedIdTokenError,
    ) as e:
        logger.error(f"Token no válido o revocado: {e}")
        return None

    except FirebaseError as e:
        logger.error(f"Error al verificar el token de Firebase: {e}")
        raise RuntimeError("Error al comunicar con Firebase") from e
