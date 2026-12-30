"""The xAI voice prompt keeps the proven pipe phrasing and the safety lines."""

from pathlib import Path

PROMPT = Path(__file__).resolve().parents[1] / "prompts" / "voice_agent_system.md"


def test_voice_prompt_has_proven_pipe_phrasing():
    text = PROMPT.read_text()
    assert "Voice Agent Builder" in text
    assert "Run the full Hagen–Poiseuille test." in text
    assert "full_test" in text
    assert "confirm=true" in text
    assert "job_id" in text
    assert "get_job_status" in text
    assert "compare_to_analytical" in text
    assert "export_for_paraview" in text
    assert "laminar-pipe-flow-case2-3d-gpu" in text
    assert "brief" in text
    assert "Default Nvidia GPU execution" in text
    assert 'backend="auto"' in text
    assert "fallback_reason" in text
    assert "build_run_artifacts" in text
    assert 'preset="deliverables"' in text
    assert "deliverables=true" in text
    assert "private_client" in text
    assert "approved public demo" in text
    assert "archive_client_results" in text
    assert "apply_client_inputs" in text
    assert "inhaler-passage-3d-pimple" in text
    assert "pimpleFoam" in text
    assert "Case Study #1 improvement campaign" in text
    assert 'reference="developed_gradient"' in text
    assert "laminar-pipe-flow-case2-3d-r1-tight" in text
    assert "get_operation_status" in text
    assert "list_operations" in text
    assert "Never retry an archive with a new run label." in text
    assert len(text.encode()) < 16000
