from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Query, Response, status
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from karvan_common.auth import (
    InvalidTokenError,
    Principal,
    build_auth_dependencies,
    make_token,
    read_token,
)
from karvan_common.ids import new_id
from karvan_common.logging_setup import setup_logging
from karvan_common.observability import install_observability
from user_service.config import Settings
from user_service.db import Base, database_is_up, make_engine, make_session_factory
from user_service.models import User
from user_service.schemas import (
    LoginRequest,
    PasswordChangeRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserListResponse,
    UserOut,
    UserUpdate,
)
from user_service.security import (
    hash_password,
    spend_dummy_verification,
    verify_password,
)

log = logging.getLogger("user_service")


def _normalise_email(email: str) -> str:
    return email.strip().lower()


def _issue_tokens(user: User, settings: Settings) -> TokenResponse:
    access = make_token(
        user.id,
        user.email,
        user.role,
        secret=settings.jwt_secret,
        issuer=settings.jwt_issuer,
        token_type="access",
        ttl_seconds=settings.access_token_ttl_seconds,
    )
    refresh = make_token(
        user.id,
        user.email,
        user.role,
        secret=settings.jwt_secret,
        issuer=settings.jwt_issuer,
        token_type="refresh",
        ttl_seconds=settings.refresh_token_ttl_seconds,
    )
    return TokenResponse(
        access_token=access,
        refresh_token=refresh,
        expires_in=settings.access_token_ttl_seconds,
        user=UserOut.model_validate(user),
    )


def _create_admin(session: Session, settings: Settings) -> None:
    email = _normalise_email(settings.admin_email)
    existing = session.scalar(select(User).where(User.email == email))
    if existing is not None:
        return
    admin = User(
        id=new_id("usr"),
        email=email,
        password_hash=hash_password(settings.admin_password),
        full_name=settings.admin_name,
        role="admin",
    )
    session.add(admin)
    try:
        session.commit()
        log.info("created initial administrator account %s", email)
    except IntegrityError:
        session.rollback()


def create_app(settings: Settings | None = None, engine: Engine | None = None) -> FastAPI:
    settings = settings or Settings()
    setup_logging("user-service")
    db_engine = engine or make_engine(settings.database_url)
    session_factory: sessionmaker = make_session_factory(db_engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        last_error: Exception | None = None
        for attempt in range(15):
            try:
                Base.metadata.create_all(db_engine)
                last_error = None
                break
            except Exception as exc:
                last_error = exc
                log.warning("database not ready (attempt %d): %s", attempt + 1, exc)
                time.sleep(1.0)
        if last_error is not None:
            raise last_error
        if settings.seed_admin:
            with session_factory() as session:
                _create_admin(session, settings)
        yield
        db_engine.dispose()

    app = FastAPI(
        title="Karvan User Service",
        description="Accounts, profiles and JWT authentication for Karvan.",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.session_factory = session_factory
    install_observability(app, "user-service", "1.0.0")
    get_current_user, require_admin = build_auth_dependencies(
        secret=settings.jwt_secret,
        issuer=settings.jwt_issuer,
    )

    def get_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    def current_user(
        principal: Principal = Depends(get_current_user),
        session: Session = Depends(get_session),
    ) -> User:
        user = session.get(User, principal.id)
        if user is None:
            raise HTTPException(
                status_code=401,
                detail="The account for this token no longer exists",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return user

    @app.get("/health", tags=["operations"])
    def health():
        return {"status": "ok", "service": "user-service", "version": "1.0.0"}

    @app.get("/ready", tags=["operations"])
    def ready():
        if not database_is_up(db_engine):
            raise HTTPException(status_code=503, detail="User database is unavailable")
        return {"status": "ready", "service": "user-service"}

    @app.post(
        "/auth/register",
        response_model=TokenResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["auth"],
    )
    def register(payload: RegisterRequest, session: Session = Depends(get_session)):
        email = _normalise_email(payload.email)
        existing = session.scalar(select(User).where(User.email == email))
        if existing is not None:
            raise HTTPException(status_code=409, detail="An account with this email already exists")
        user = User(
            id=new_id("usr"),
            email=email,
            password_hash=hash_password(payload.password),
            full_name=payload.full_name,
            role="customer",
        )
        session.add(user)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            raise HTTPException(status_code=409, detail="An account with this email already exists")
        session.refresh(user)
        log.info("registered user id=%s", user.id)
        return _issue_tokens(user, settings)

    @app.post("/auth/login", response_model=TokenResponse, tags=["auth"])
    def login(payload: LoginRequest, session: Session = Depends(get_session)):
        email = _normalise_email(payload.email)
        user = session.scalar(select(User).where(User.email == email))
        if user is None:
            spend_dummy_verification()
            raise HTTPException(
                status_code=401,
                detail="Incorrect email or password",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not verify_password(payload.password, user.password_hash):
            raise HTTPException(
                status_code=401,
                detail="Incorrect email or password",
                headers={"WWW-Authenticate": "Bearer"},
            )
        log.info("login user id=%s", user.id)
        return _issue_tokens(user, settings)

    @app.post("/auth/refresh", response_model=TokenResponse, tags=["auth"])
    def refresh(payload: RefreshRequest, session: Session = Depends(get_session)):
        try:
            principal = read_token(
                payload.refresh_token,
                secret=settings.jwt_secret,
                issuer=settings.jwt_issuer,
                expected_type="refresh",
            )
        except InvalidTokenError as exc:
            raise HTTPException(
                status_code=401,
                detail=str(exc),
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc
        user = session.get(User, principal.id)
        if user is None:
            raise HTTPException(status_code=401, detail="The account for this token no longer exists")
        return _issue_tokens(user, settings)

    @app.get("/users/me", response_model=UserOut, tags=["users"])
    def read_profile(user: User = Depends(current_user)):
        return user

    @app.patch("/users/me", response_model=UserOut, tags=["users"])
    def update_profile(
        payload: UserUpdate,
        user: User = Depends(current_user),
        session: Session = Depends(get_session),
    ):
        changes = payload.model_dump(exclude_unset=True)
        if not changes:
            raise HTTPException(status_code=422, detail="Provide at least one field to update")
        if "full_name" in changes and changes["full_name"] is None:
            raise HTTPException(status_code=422, detail="Full name cannot be blank")
        for field, value in changes.items():
            setattr(user, field, value)
        session.commit()
        session.refresh(user)
        return user

    @app.post("/users/me/password", status_code=status.HTTP_204_NO_CONTENT, tags=["users"])
    def change_password(
        payload: PasswordChangeRequest,
        user: User = Depends(current_user),
        session: Session = Depends(get_session),
    ):
        if not verify_password(payload.current_password, user.password_hash):
            raise HTTPException(status_code=400, detail="Current password is incorrect")
        user.password_hash = hash_password(payload.new_password)
        session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.get("/users", response_model=UserListResponse, tags=["users"], dependencies=[Depends(require_admin)])
    def list_users(
        session: Session = Depends(get_session),
        page: int = Query(default=1, ge=1),
        limit: int = Query(default=20, ge=1, le=100),
    ):
        total = session.scalar(select(func.count()).select_from(User)) or 0
        users = list(
            session.scalars(
                select(User).order_by(User.created_at.desc()).offset((page - 1) * limit).limit(limit)
            ).all()
        )
        pages = (total + limit - 1) // limit if total else 0
        return UserListResponse(
            items=[UserOut.model_validate(user) for user in users],
            page=page,
            limit=limit,
            total=total,
            pages=pages,
        )

    @app.get("/users/{user_id}", response_model=UserOut, tags=["users"], dependencies=[Depends(require_admin)])
    def get_user(user_id: str, session: Session = Depends(get_session)):
        user = session.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="User not found")
        return user

    return app


app = create_app()
