"""JWT authentication with Argon2 passwords and database-backed user checks."""
from datetime import datetime, timedelta, timezone
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field, StringConstraints, field_validator
from pwdlib import PasswordHash
from psycopg.errors import UniqueViolation

from config import JWT_SECRET
from database import get_connection
from models import InputModel, Name

router = APIRouter()
password_hash = PasswordHash.recommended()
SECRET_KEY = JWT_SECRET
ALGORITHM = 'HS256'
TOKEN_EXPIRE_HOURS = 8
security = HTTPBearer(auto_error=False)
Email = Annotated[str, StringConstraints(strip_whitespace=True, max_length=150,
                                       pattern=r'^[^\s@]+@[^\s@]+\.[^\s@]+$')]


class UserLogin(InputModel):
    email: Email
    password: Annotated[str, Field(min_length=1, max_length=128)]

    @field_validator('email')
    @classmethod
    def normalize_email(cls, value):
        return value.lower()


class UserRegister(UserLogin):
    full_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    password: Annotated[str, Field(min_length=8, max_length=128)]


@router.post('/register', status_code=201)
def register_user(user: UserRegister):
    try:
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute('SELECT user_id FROM users WHERE lower(email) = %s', (user.email,))
            if cur.fetchone():
                raise HTTPException(409, 'Email already registered')
            cur.execute('''INSERT INTO users (full_name, email, password_hash)
                           VALUES (%s, %s, %s) RETURNING user_id''',
                        (user.full_name, user.email, password_hash.hash(user.password)))
            user_id = cur.fetchone()[0]
        return {'message': 'User registered successfully', 'user_id': user_id}
    except UniqueViolation as exc:
        raise HTTPException(409, 'Email already registered') from exc


@router.post('/login')
def login_user(user: UserLogin):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('''SELECT user_id, full_name, email, password_hash
                       FROM users WHERE lower(email) = %s''', (user.email,))
        row = cur.fetchone()
    try:
        valid = row is not None and password_hash.verify(user.password, row[3])
    except (ValueError, TypeError):
        valid = False
    if not valid:
        raise HTTPException(401, 'Invalid email or password')
    token = jwt.encode({
        'user_id': row[0], 'email': row[2],
        'exp': datetime.now(timezone.utc) + timedelta(hours=TOKEN_EXPIRE_HOURS),
    }, SECRET_KEY, algorithm=ALGORITHM)
    return {'message': 'Login successful', 'user_id': row[0], 'full_name': row[1],
            'access_token': token, 'token_type': 'bearer'}


def get_current_user(credentials: HTTPAuthorizationCredentials | None = Depends(security)):
    unauthorized = HTTPException(401, 'Invalid or expired token',
                                 headers={'WWW-Authenticate': 'Bearer'})
    if credentials is None:
        raise unauthorized
    try:
        payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=[ALGORITHM],
                             options={'require': ['exp', 'user_id', 'email']})
        if type(payload['user_id']) is not int or payload['user_id'] < 1:
            raise unauthorized
    except jwt.InvalidTokenError as exc:
        raise unauthorized from exc
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('SELECT user_id, email FROM users WHERE user_id = %s', (payload['user_id'],))
        row = cur.fetchone()
    if row is None:
        raise unauthorized
    return {'user_id': row[0], 'email': row[1]}
