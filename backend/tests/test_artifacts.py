import os
import pytest


@pytest.mark.mock
def test_artifact_persistence(tmp_path, db_session):
    from app.models import Artifact, Execution

    # create execution
    ex = Execution(prompt="artifact test", status=__import__("app.models", fromlist=["ExecutionStatus"]).ExecutionStatus.CREATED)
    db_session.add(ex)
    db_session.flush()

    file_path = tmp_path / "artifact.txt"
    file_path.write_text("hello artifact")
    assert file_path.exists()

    art = Artifact(execution_id=ex.id, name="artifact.txt", kind="file", uri=str(file_path), size_bytes=file_path.stat().st_size)
    db_session.add(art)
    db_session.commit()

    # reload
    reloaded = db_session.query(Artifact).filter(Artifact.execution_id == ex.id).first()
    assert reloaded is not None
    assert os.path.exists(reloaded.uri)
    assert open(reloaded.uri).read() == "hello artifact"
