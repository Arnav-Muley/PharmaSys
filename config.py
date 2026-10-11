"""Local configuration. Environment variables override the private .env file."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name('.env'))

DATABASE_URL = os.getenv('DATABASE_URL', '')
JWT_SECRET = os.getenv('JWT_SECRET', '')
CORS_ORIGINS = [origin.strip() for origin in os.getenv(
    'CORS_ORIGINS', 'http://localhost:5173,http://127.0.0.1:5173'
).split(',') if origin.strip()]

if not DATABASE_URL:
    raise RuntimeError('Set DATABASE_URL in .env. See .env.example.')
if len(JWT_SECRET) < 32 or JWT_SECRET.startswith('replace-with'):
    raise RuntimeError('Set JWT_SECRET to a random secret of at least 32 characters.')
