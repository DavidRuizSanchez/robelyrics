"""Auth: hash de passwords (bcrypt) + JWT (PyJWT, HS256) + revocation lazy."""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import RevokedToken, User
from app.db.session import get_db

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)
# bcrypt limita a 72 bytes; truncamos defensivamente para passwords largas en Unicode.
_MAX_PWD_BYTES = 72


def _to_bcrypt_bytes(plain: str) -> bytes:
    b = plain.encode("utf-8")
    return b[:_MAX_PWD_BYTES]


def hash_password(plain: str) -> str:
    salt = bcrypt.gensalt(rounds=get_settings().bcrypt_rounds)
    return bcrypt.hashpw(_to_bcrypt_bytes(plain), salt).decode("ascii")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(_to_bcrypt_bytes(plain), hashed.encode("ascii"))
    except Exception:  # noqa: BLE001
        return False


def create_access_token(subject: str | int) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(subject),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_ttl_min)).timestamp()),
        # jti único: permite revocar este token concreto en /auth/logout
        # sin tocar JWT_SECRET ni cerrar todas las sesiones.
        "jti": secrets.token_hex(16),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algo)


def decode_token(token: str) -> dict[str, Any] | None:
    settings = get_settings()
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algo])
    except jwt.InvalidTokenError:
        return None


def create_admin_action_token(
    post_id: int, action: str, *, ttl_hours: int = 168
) -> str:
    """JWT firmado para que el admin pueda aprobar/rechazar un post con un
    click desde el email, sin estar logueado. TTL por defecto 7 días.

    El claim `purpose='admin_action'` lo separa de los access tokens normales
    para que no sean intercambiables.
    """
    if action not in {"approve", "reject"}:
        raise ValueError("action debe ser 'approve' o 'reject'")
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "purpose": "admin_action",
        "post_id": post_id,
        "action": action,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=ttl_hours)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algo)


def decode_admin_action_token(token: str) -> dict[str, Any] | None:
    """Devuelve el payload solo si es un token válido de admin-action."""
    data = decode_token(token)
    if not data:
        return None
    if data.get("purpose") != "admin_action":
        return None
    if data.get("action") not in {"approve", "reject"}:
        return None
    if not isinstance(data.get("post_id"), int):
        return None
    return data


def create_youtube_ingest_token(
    queue_ids: list[int], *, ttl_hours: int = 168
) -> str:
    """JWT firmado para aprobar con un click un batch de vídeos encolados en
    youtube_ingest_queue, desde el email, sin estar logueado. TTL 7 días.

    El claim `purpose='youtube_ingest'` lo separa de los access tokens y de los
    admin-action de blog para que no sean intercambiables.
    """
    if not queue_ids:
        raise ValueError("queue_ids no puede estar vacío")
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "purpose": "youtube_ingest",
        "queue_ids": [int(i) for i in queue_ids],
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=ttl_hours)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algo)


def decode_youtube_ingest_token(token: str) -> dict[str, Any] | None:
    """Devuelve el payload solo si es un token válido de youtube_ingest."""
    data = decode_token(token)
    if not data:
        return None
    if data.get("purpose") != "youtube_ingest":
        return None
    ids = data.get("queue_ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, int) for i in ids):
        return None
    return data


def create_corpus_retire_token(queue_id: int, *, ttl_hours: int = 336) -> str:
    """JWT para RETIRAR del corpus un vídeo ya ingerido, desde el correo semanal.

    Purpose propio (`corpus_retire`): un token de aprobar (`youtube_ingest`) no
    puede borrar nada, ni al revés. Retirar no se deshace, así que el enlace del
    correo solo abre una confirmación; borra el POST de esa página.
    """
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "purpose": "corpus_retire",
        "queue_id": int(queue_id),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=ttl_hours)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algo)


def decode_corpus_retire_token(token: str) -> dict[str, Any] | None:
    data = decode_token(token)
    if not data or data.get("purpose") != "corpus_retire":
        return None
    if not isinstance(data.get("queue_id"), int):
        return None
    return data


_CLIP_ACTIONS = {"approve", "reject"}


def create_clip_action_token(
    clip_id: int, action: str, *, ttl_hours: int = 336
) -> str:
    """JWT firmado para aprobar o descartar UN clip propuesto desde el email.

    Un token por clip y por acción, nunca uno que se los lleve todos: un clip es
    un vídeo de otra persona publicado sin pedir permiso, y eso se decide de uno
    en uno. Mismo criterio que el correo de oportunidades SEO, donde «publicar
    todos» habría sido auto-publicación por descuido.

    El claim `purpose='clip_action'` lo separa de los demás tokens de acción
    (blog, ingesta de YouTube, oportunidades SEO) para que no sean
    intercambiables: reenviar un correo no puede disparar otra cosa.
    """
    if action not in _CLIP_ACTIONS:
        raise ValueError(f"acción no permitida: {action}")
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "purpose": "clip_action",
        "clip_id": int(clip_id),
        "action": action,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=ttl_hours)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algo)


def decode_clip_action_token(token: str) -> dict[str, Any] | None:
    """Devuelve el payload solo si es un token válido de clip_action."""
    data = decode_token(token)
    if not data:
        return None
    if data.get("purpose") != "clip_action":
        return None
    if data.get("action") not in _CLIP_ACTIONS:
        return None
    if not isinstance(data.get("clip_id"), int):
        return None
    return data


_IG_SEMANA_ACTIONS = {"approve", "discard"}


def create_ig_semana_token(semana_id: int, action: str, *, ttl_hours: int = 168) -> str:
    """JWT para aprobar o descartar la sección «esta semana en nuestro Instagram» del
    boletín desde el correo de vista previa. Purpose propio: un token de otro correo
    no puede aprobar esto, ni al revés."""
    if action not in _IG_SEMANA_ACTIONS:
        raise ValueError(f"acción no permitida: {action}")
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "purpose": "ig_semana",
        "semana_id": int(semana_id),
        "action": action,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=ttl_hours)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algo)


def decode_ig_semana_token(token: str) -> dict[str, Any] | None:
    data = decode_token(token)
    if not data or data.get("purpose") != "ig_semana":
        return None
    if data.get("action") not in _IG_SEMANA_ACTIONS:
        return None
    if not isinstance(data.get("semana_id"), int):
        return None
    return data


_SEO_ACTIONS = {"approve", "discard", "apply"}


def create_seo_opportunity_token(
    opportunity_ids: list[int], action: str, *, ttl_hours: int = 336
) -> str:
    """JWT firmado para mover oportunidades SEO desde el correo, sin estar logueado.

    Una acción por token: `approve` autoriza a PREPARAR un borrador, `apply` a
    publicarlo y `discard` a descartar. Separarlas es lo que hace que el circuito
    sea de dos fases de verdad — con un token genérico, el primer clic podría
    acabar publicando.

    TTL de 14 días: el correo es semanal y conviene que el de la semana pasada
    siga sirviendo, pero no eternamente.
    """
    if not opportunity_ids:
        raise ValueError("opportunity_ids no puede estar vacío")
    if action not in _SEO_ACTIONS:
        raise ValueError(f"acción no permitida: {action}")
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "purpose": "seo_opportunity",
        "action": action,
        "opportunity_ids": [int(i) for i in opportunity_ids],
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=ttl_hours)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algo)


def decode_seo_opportunity_token(token: str) -> dict[str, Any] | None:
    """Devuelve el payload solo si es un token válido de seo_opportunity."""
    data = decode_token(token)
    if not data:
        return None
    if data.get("purpose") != "seo_opportunity":
        return None
    if data.get("action") not in _SEO_ACTIONS:
        return None
    ids = data.get("opportunity_ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, int) for i in ids):
        return None
    return data


# `force`: «Publicar tal cual» de una pieza retenida por el juez (correo del calendario,
# 02-12-2026). Pone `force_publish` y la programa; las guardas de verdad corren igual.
_PROPOSAL_ACTIONS = {"merge", "new", "discard", "force"}


def create_proposal_action_token(
    proposal_id: int, action: str, *, target: str | None = None,
    keywords: list[str] | None = None, ttl_hours: int = 336,
) -> str:
    """JWT para decidir una propuesta del blog desde el correo de los lunes.

    El correo no admite un desplegable fiable, así que el selector son botones: uno
    por página que se puede ampliar, «contenido nuevo» y «rechazar». El destino va
    DENTRO del token: reenviar el enlace de «ampliar /personas» no puede acabar
    ampliando otra página. Y ninguno publica: fusionar solo PREPARA el borrador.
    """
    if action not in _PROPOSAL_ACTIONS:
        raise ValueError(f"acción no permitida: {action}")
    if action == "merge" and not target:
        raise ValueError("merge necesita destino")
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "purpose": "proposal_action",
        "action": action,
        "proposal_id": int(proposal_id),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=ttl_hours)).timestamp()),
    }
    if target:
        payload["target"] = target
    # El grupo de keywords que va a ese destino: cada botón funde SU grupo.
    if keywords:
        payload["keywords"] = [str(k) for k in keywords]
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algo)


def decode_proposal_action_token(token: str) -> dict[str, Any] | None:
    """Devuelve el payload solo si es un token válido de proposal_action."""
    data = decode_token(token)
    if not data or data.get("purpose") != "proposal_action":
        return None
    if data.get("action") not in _PROPOSAL_ACTIONS:
        return None
    if not isinstance(data.get("proposal_id"), int):
        return None
    if data["action"] == "merge" and not isinstance(data.get("target"), str):
        return None
    return data


def get_current_user(
    token: str | None = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing token")
    data = decode_token(token)
    if not data or "sub" not in data:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid token")
    # Revocation check: el jti debe NO estar en revoked_tokens. Tokens
    # antiguos (pre-jti, emitidos antes de Ola 1.6) no llevan claim — los
    # tratamos como válidos para no romper sesiones activas; expirarán
    # naturalmente en ≤30 días.
    jti = data.get("jti")
    if jti:
        revoked = (
            db.query(RevokedToken.id).filter(RevokedToken.jti == jti).first()
        )
        if revoked:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="token revoked")
    try:
        user_id = int(data["sub"])
    except (TypeError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid sub") from None
    user = db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="user not found")
    # Bulk revocation: si tras emitir el token el user reseteo password
    # (o un admin forzó cierre), tokens_invalid_before > iat → 401.
    if user.tokens_invalid_before is not None:
        iat = data.get("iat")
        if iat is not None and int(user.tokens_invalid_before.timestamp()) >= int(iat):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="session invalidated · please log in again",
            )
    return user


def get_optional_user(
    token: str | None = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User | None:
    """Como get_current_user pero devuelve None si no hay sesión válida (no 401).
    Para endpoints públicos que quieren identificar al usuario si lo hay (p.ej.
    reportar una errata: cualquiera puede, pero si está logueado se anota quién)."""
    if not token:
        return None
    try:
        return get_current_user(token=token, db=db)
    except HTTPException:
        return None


def revoke_all_user_tokens(db: Session, user_id: int) -> bool:
    """Cierra todas las sesiones activas del user.

    Mecanismo: actualiza users.tokens_invalid_before = now(). En el
    siguiente request, get_current_user compara payload.iat contra ese
    timestamp y rechaza si iat < tokens_invalid_before.

    Ventaja vs añadir cada jti a revoked_tokens: O(1) para "revocar todo"
    y O(1) para verificar (ya tenemos el user en el query principal).
    """
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        return False
    user.tokens_invalid_before = datetime.now(timezone.utc)
    db.commit()
    return True


def revoke_token(db: Session, token: str) -> bool:
    """Revoca un JWT añadiendo su jti a la tabla revoked_tokens. Idempotente.
    Devuelve True si se ha revocado (o ya estaba revocado), False si el
    token es inválido o no tiene jti."""
    data = decode_token(token)
    if not data:
        return False
    jti = data.get("jti")
    if not jti:
        return False
    try:
        user_id = int(data.get("sub", "0"))
    except (TypeError, ValueError):
        return False
    exp = data.get("exp")
    if not exp:
        return False
    # idempotente: si ya está, no insertamos otra fila
    if db.query(RevokedToken.id).filter(RevokedToken.jti == jti).first():
        return True
    db.add(
        RevokedToken(
            jti=jti,
            user_id=user_id,
            expires_at=datetime.fromtimestamp(int(exp), tz=timezone.utc),
        )
    )
    db.commit()
    return True


def get_current_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin required")
    return user
