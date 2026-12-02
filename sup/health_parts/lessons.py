"""Plan chooser lessons; explicit call-time context preserves public dependency seams."""
# LIBRARY_ADMISSION: read-only journal health validation | Python@3.12 stdlib | fcntl.flock, read_text, open,
#     exists, is_symlink | Python 3.12 Library Reference pathlib and fcntl, checked 2026-11-27 |
#     sup/health_parts/lessons.py


def bad_lessons(_module_context, /, text):
    """Lessons start at '^<n>. ' with n greater than every earlier lesson number (a numbered list inside a lesson is a continuation).
    Returns [(n, text)] whose text, without the trailing '(YYYY-MM-DD)', is numeric-only or shorter than 40 characters."""
    from lesson_inventory import inventory,body
    try:rows=inventory(text,validate_bodies=False)
    except ValueError as error:return [('inventory',str(error))]
    bad=[]
    for n,text in rows:
        try:body(text)
        except ValueError:bad.append((n,text))
    return bad


def lessons_alerts(_module_context, /, path):
    from lessons.recovery import JournalRefusal, validate_pending_locked
    import fcntl

    try:
        text = _module_context['Path'](path).read_text(encoding="utf-8")
    except OSError as e:
        return {"lessons-text": ("CRIT", f"standing lessons unreadable: {e}")}
    bad = _module_context['bad_lessons'](text)
    rules = _module_context['Path'](path).parent
    journal_alert = {}
    lock_path = rules / 'standing-lessons.md.lock'
    try:
        with lock_path.open('rb') as lock:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            try:
                pending_valid = validate_pending_locked(rules)
            except JournalRefusal:
                journal_alert = {'lessons-journal-recovery': (
                    'CRIT', 'lesson journal recovery refused; intent retained')}
            else:
                if pending_valid is True:
                    journal_alert = {'lessons-journal-recovery': (
                        'CRIT', 'valid lesson publication pending recovery; intent retained')}
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
    except BlockingIOError:
        pass
    except OSError:
        pending = rules / '.standing-lessons.pending'
        if pending.exists() or pending.is_symlink():
            journal_alert = {'lessons-journal-recovery': (
                'CRIT', 'lesson journal recovery refused; intent retained')}
    shadow = _module_context['lesson_index_alerts'](rules)
    shadow.update(journal_alert)
    if not bad:
        return shadow
    return {**shadow, "lessons-text": ("CRIT", f"{len(bad)} standing lesson(s) have no real text (numeric-only or < 40 chars): "
                             + ", ".join(f"{n} «{t[:30]}»" for n, t in bad[:8]) + " (lesson 247: add lessons only via sup/add-lesson.sh \"<text>\")")}


def lesson_index_alerts(_module_context, /, rules):
    """WARN-only index/selection shadow check; prompt consumers are unchanged.

    Run within the existing lessons-text observation budget. Even dependency,
    lock, or deadline failures here remain WARN; text-quality CRIT is unchanged.
    """
    try:
        try:
            from .lesson_select import check_shadow
        except ImportError:
            from lesson_select import check_shadow
        check_shadow(rules)
        return {}
    except (Exception, _module_context['ObservationDeadline']) as exc:
        return {'lessons-index-shadow': ('WARN',
                f'lesson index shadow validation: {type(exc).__name__}: {str(exc)[:200]}')}
