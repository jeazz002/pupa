import os
from sqlalchemy import create_engine
import psycopg
from sqlalchemy.orm import DeclarativeBase, sessionmaker

engine = create_engine("postgresql+psycopg://", creator=lambda: psycopg.connect(os.environ['DATABASE_URL']), pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine)

class Base(DeclarativeBase):
    pass
