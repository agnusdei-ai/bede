"""Medium by default; a sitting whose replies run slow drops to low."""
from services import lesson_pace


def test_two_slow_replies_in_a_row_switch_that_sitting_only():
    lesson_pace.note("a", 12.0)
    assert not lesson_pace.quick("a")
    lesson_pace.note("a", 9.0)
    assert lesson_pace.quick("a")
    assert not lesson_pace.quick("b")
    lesson_pace.note("a", 1.0)
    assert lesson_pace.quick("a")          # stays for the rest of the sitting


def test_a_quick_reply_clears_one_slow_one():
    for seconds in (12.0, 3.0, 12.0):
        lesson_pace.note("c", seconds)
    assert not lesson_pace.quick("c")


def test_without_a_session_id_nothing_changes():
    lesson_pace.note(None, 99.0)
    lesson_pace.note(None, 99.0)
    assert not lesson_pace.quick(None)


def test_the_route_times_replies_and_the_lesson_reads_the_result():
    import inspect

    from routers import tutor
    from services import ai_service

    assert "lesson_pace.note(req.session_id" in inspect.getsource(tutor)
    assert "lesson_pace.quick(session_id)" in inspect.getsource(ai_service.stream_tutor_response)
