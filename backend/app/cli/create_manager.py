
from getpass import getpass

from sqlalchemy import func, select
import app.models
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.user import User


def create_manager():
    db = SessionLocal()

    try:
        # Allow bootstrap only when the users table is empty.
        existing_users = db.scalar(
            select(func.count()).select_from(User)
        )

        if existing_users:
            print("Error: Users already exist. Bootstrap is disabled.")
            return

        branch_id = int(input("Branch ID: "))

        # Verify that the branch exists.


        from sqlalchemy import text

        branch_exists = db.execute(
            text(
                "SELECT 1 FROM branches "
                "WHERE branch_id = :branch_id"
            ),
            {"branch_id": branch_id},
        ).first()

        if branch_exists is None:
            print("Error: Branch does not exist.")
            return

        full_name = input("Manager full name: ").strip()
        username = input("Manager username: ").strip()

        if not full_name or not username:
            print("Error: Name and username are required.")
            return

        password = getpass("Manager password: ")
        confirmation = getpass("Confirm password: ")

        if len(password) < 12:
            print("Error: Password must be at least 12 characters.")
            return

        if password != confirmation:
            print("Error: Passwords do not match.")
            return

        manager = User(
            branch_id=branch_id,
            full_name=full_name,
            username=username,
            password_hash=hash_password(password),
            role="manager",
            is_active=True,
            can_manage_exchange_rates=True,
        )

        db.add(manager)
        db.commit()

        print(f"Manager created successfully. User ID: {manager.user_id}")

    except ValueError:
        db.rollback()
        print("Error: Branch ID must be a number.")

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


if __name__ == "__main__":
    create_manager()
