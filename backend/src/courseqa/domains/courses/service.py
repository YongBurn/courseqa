"""课程、成员授权与角色规则。"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from courseqa.errors import LAST_TEACHER, NOT_FOUND, err
from courseqa.infrastructure.orm import Course, CourseMember, MemberRole, User


async def list_user_courses(
    db: AsyncSession, user_id: uuid.UUID
) -> list[tuple[Course, CourseMember]]:
    rows = (
        await db.execute(
            select(Course, CourseMember)
            .join(CourseMember, CourseMember.course_id == Course.id)
            .where(CourseMember.user_id == user_id, Course.is_enabled.is_(True))
            .order_by(Course.name)
        )
    ).all()
    return [(course, member) for course, member in rows]


async def create_course(
    db: AsyncSession,
    *,
    name: str,
    description: str,
    teacher_id: uuid.UUID,
    created_by: uuid.UUID,
) -> Course:
    teacher = (
        await db.execute(select(User).where(User.id == teacher_id, User.is_active.is_(True)))
    ).scalar_one_or_none()
    if teacher is None:
        raise err(*NOT_FOUND)
    course = Course(name=name.strip()[:128], description=description.strip(), created_by=created_by)
    db.add(course)
    await db.flush()
    db.add(CourseMember(course_id=course.id, user_id=teacher_id, role=MemberRole.teacher))
    await db.flush()
    return course


async def find_member(
    db: AsyncSession, *, course_id: uuid.UUID, user_id: uuid.UUID
) -> CourseMember | None:
    return (
        await db.execute(
            select(CourseMember).where(
                CourseMember.course_id == course_id, CourseMember.user_id == user_id
            )
        )
    ).scalar_one_or_none()


async def add_or_update_member(
    db: AsyncSession, *, course_id: uuid.UUID, user: User, role: MemberRole
) -> CourseMember:
    member = await find_member(db, course_id=course_id, user_id=user.id)
    if member is None:
        member = CourseMember(course_id=course_id, user_id=user.id, role=role)
        db.add(member)
    else:
        member.role = role
    await db.flush()
    return member


async def remove_member(
    db: AsyncSession, *, course_id: uuid.UUID, user_id: uuid.UUID
) -> CourseMember:
    member = await find_member(db, course_id=course_id, user_id=user_id)
    if member is None:
        raise err(*NOT_FOUND)
    if member.role == MemberRole.teacher:
        teacher_count = (
            await db.execute(
                select(func.count())
                .select_from(CourseMember)
                .where(
                    CourseMember.course_id == course_id,
                    CourseMember.role == MemberRole.teacher,
                )
            )
        ).scalar_one()
        if teacher_count <= 1:
            raise err(*LAST_TEACHER)
    await db.delete(member)
    return member


async def list_members(
    db: AsyncSession, course_id: uuid.UUID
) -> list[tuple[CourseMember, User]]:
    rows = (
        await db.execute(
            select(CourseMember, User)
            .join(User, User.id == CourseMember.user_id)
            .where(CourseMember.course_id == course_id)
            .order_by(CourseMember.role, User.display_name)
        )
    ).all()
    return [(member, user) for member, user in rows]
