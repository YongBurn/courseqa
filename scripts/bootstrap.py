"""初始化受控账号与演示课程。

用法（在项目根目录）：
    COURSEQA_ADMIN_PASSWORD='...' python scripts/bootstrap.py
    COURSEQA_ADMIN_PASSWORD='...' python scripts/bootstrap.py --demo

不提供默认管理员密码；管理员账号只在显式提供密码时创建。
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "src"))

from courseqa.config import get_settings
from courseqa.domains.auth import security
from courseqa.domains.courses.service import add_or_update_member, create_course
from courseqa.infrastructure.database import create_engine_and_session
from courseqa.infrastructure.orm import Course, CourseMember, MemberRole, User, UserRole
from sqlalchemy import select

DEMO_PASSWORD = os.getenv("COURSEQA_DEMO_PASSWORD", "Demo-pass-2026")
DEMO_COURSE = "数据库原理（合成演示课程）"


async def ensure_user(
    db, username: str, password: str, display_name: str, role: UserRole
) -> tuple[User, bool]:
    user = (
        await db.execute(select(User).where(User.username == username))
    ).scalar_one_or_none()
    if user is not None:
        return user, False
    user = User(
        username=username,
        password_hash=security.hash_password(password),
        display_name=display_name,
        role=role,
    )
    db.add(user)
    await db.flush()
    return user, True


async def ensure_demo_course(db, teacher: User, students: list[User]) -> Course:
    course = (
        await db.execute(select(Course).where(Course.name == DEMO_COURSE))
    ).scalar_one_or_none()
    if course is None:
        course = await create_course(
            db,
            name=DEMO_COURSE,
            description="用于本地演示与自动化测试的合成课程；不包含真实课程资料。",
            teacher_id=teacher.id,
            created_by=teacher.id,
        )
    member = (
        await db.execute(
            select(CourseMember).where(
                CourseMember.course_id == course.id, CourseMember.user_id == teacher.id
            )
        )
    ).scalar_one_or_none()
    if member is None:
        await add_or_update_member(db, course_id=course.id, user=teacher, role=MemberRole.teacher)
    for student in students:
        await add_or_update_member(db, course_id=course.id, user=student, role=MemberRole.student)
    return course


async def bootstrap(demo: bool) -> None:
    settings = get_settings()
    engine, session_factory = create_engine_and_session(settings)
    async with session_factory() as db:
        admin_password = os.getenv("COURSEQA_ADMIN_PASSWORD", "")
        admin = (
            await db.execute(select(User).where(User.username == "admin"))
        ).scalar_one_or_none()
        if admin is None:
            if not admin_password:
                raise SystemExit(
                    "未找到 admin 账号。请通过 COURSEQA_ADMIN_PASSWORD 提供初始管理员密码。"
                )
            if len(admin_password) < 10:
                raise SystemExit("管理员密码至少 10 个字符。")
            admin, _ = await ensure_user(
                db, "admin", admin_password, "系统管理员", UserRole.admin
            )
            print("已创建管理员账号 admin。")
        else:
            print("管理员账号已存在，未修改密码。")

        if demo:
            teacher, _ = await ensure_user(
                db, "teacher_demo", DEMO_PASSWORD, "演示教师", UserRole.teacher
            )
            student, _ = await ensure_user(
                db, "student_demo", DEMO_PASSWORD, "演示学生甲", UserRole.student
            )
            student2, _ = await ensure_user(
                db, "student_other", DEMO_PASSWORD, "演示学生乙", UserRole.student
            )
            course = await ensure_demo_course(db, teacher, [student, student2])
            print(f"演示课程：{course.name} ({course.id})")
            print("演示账号：teacher_demo / student_demo / student_other")
            print(f"演示密码：{DEMO_PASSWORD}（仅用于本地演示，请勿用于真实部署）")
        await db.commit()
    await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true", help="同时创建演示课程与账号")
    args = parser.parse_args()
    asyncio.run(bootstrap(args.demo))


if __name__ == "__main__":
    main()
