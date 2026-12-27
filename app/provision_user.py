"""Provision users from a trusted operator shell; public registration is disabled."""
import argparse
from sqlalchemy import select
from .database import SessionLocal
from .models import Role, Technician, User
from .security import hash_password


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--email', required=True)
    parser.add_argument('--password', required=True)
    parser.add_argument('--role', choices=[x.value for x in Role], required=True)
    parser.add_argument('--technician-id', type=int)
    args = parser.parse_args()
    if len(args.password) < 14:
        parser.error('Use a unique password of at least 14 characters.')
    role = Role(args.role)
    if role == Role.TECHNICIAN and not args.technician_id:
        parser.error('A technician account requires --technician-id.')
    if role != Role.TECHNICIAN and args.technician_id is not None:
        parser.error('--technician-id is valid only for a TECHNICIAN account.')
    db = SessionLocal()
    try:
        email = args.email.strip().lower()
        if db.scalar(select(User).where(User.email == email)):
            parser.error('That account already exists; refusing to overwrite it.')
        if role == Role.TECHNICIAN and db.get(Technician, args.technician_id) is None:
            parser.error('Technician record does not exist.')
        db.add(User(email=email, password_hash=hash_password(args.password), role=role, technician_id=args.technician_id))
        db.commit()
        print(f'{role.value} account created: {email}')
    finally:
        db.close()


if __name__ == '__main__': main()
