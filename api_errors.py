"""Translate expected database failures without exposing SQL or credentials."""
import logging

import psycopg
from fastapi import HTTPException

logger = logging.getLogger(__name__)


def database_error(exc):
    if isinstance(exc, psycopg.errors.UniqueViolation):
        return HTTPException(409, 'A record with these details already exists.')
    if isinstance(exc, (psycopg.errors.ForeignKeyViolation, psycopg.errors.RestrictViolation)):
        return HTTPException(409, 'This record is in use. Remove dependent records first.')
    if isinstance(exc, (psycopg.errors.CheckViolation, psycopg.errors.NotNullViolation,
                        psycopg.errors.RaiseException)):
        message = str(exc).splitlines()[0].lower()
        if 'stock' in message:
            return HTTPException(409, 'Insufficient stock for this operation.')
        if 'expir' in message:
            return HTTPException(409, 'Expired batches cannot be sold.')
        return HTTPException(409, 'This operation violates a database integrity rule.')
    if isinstance(exc, psycopg.DataError):
        return HTTPException(422, 'A value is outside the database limits.')
    if isinstance(exc, psycopg.OperationalError):
        return HTTPException(503, 'Database unavailable. Please try again.')
    logger.error('Unexpected database failure: %s', type(exc).__name__)
    return HTTPException(500, 'The operation could not be completed. Check the backend logs.')
