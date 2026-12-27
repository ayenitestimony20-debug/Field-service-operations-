"""Create the first administrator without exposing public account registration."""
import argparse
from sqlalchemy import select
from .database import SessionLocal
from .models import Role, User
from .security import hash_password


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--email', required=True)
    parser.add_argument('--password', required=True)
    args = parser.parse_args()
    if len(args.password) < 14:
        parser.error('Use a unique administrator password of at least 14 characters.')
    db = SessionLocal()
    try:
        email = args.email.strip().lower()
        if db.scalar(select(User).where(User.email == email)):
            parser.error('That account already exists; refusing to overwrite it.')
        user = User(email=email, password_hash=hash_password(args.password), role=Role.ADMIN)
        db.add(user); db.commit()
        print(f'Administrator created: {email}')
    finally:
        db.close()


if __name__ == '__main__': main()
