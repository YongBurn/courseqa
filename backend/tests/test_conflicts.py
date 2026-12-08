import uuid

from courseqa.domains.qa.conflicts import detect_evidence_conflicts
from courseqa.domains.retrieval.service import Evidence


def _evidence(text: str, page: int) -> Evidence:
    return Evidence(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        version_id=uuid.uuid4(),
        document_title="测试资料",
        version_no=1,
        page_no=page,
        heading_path="",
        text=text,
        content_hash="x",
        token_count=len(text),
    )


def test_detects_opposite_polarity_with_high_overlap():
    conflicts = detect_evidence_conflicts(
        [
            _evidence("数据库管理系统支持自主存取控制，用户可转授权限。", 1),
            _evidence("数据库管理系统不支持自主存取控制，用户不可转授权限。", 2),
        ]
    )
    assert len(conflicts) == 1
    assert conflicts[0]["left"]["page_no"] == 1
    assert conflicts[0]["right"]["page_no"] == 2


def test_does_not_treat_normal_level_difference_as_conflict():
    conflicts = detect_evidence_conflicts(
        [
            _evidence("C2级数据库管理系统支持自主存取控制。", 1),
            _evidence("B1级数据库管理系统支持强制存取控制。", 2),
        ]
    )
    assert conflicts == []
