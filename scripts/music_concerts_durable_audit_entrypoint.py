"""Fail-closed CLI entrypoint; only fixed diagnostic labels may leave stderr."""
import sys

ERROR_TYPES = {
    ImportError: "import_error", ModuleNotFoundError: "missing_module",
    SyntaxError: "syntax_error", AttributeError: "attribute_error",
    NameError: "name_error", AssertionError: "assertion_error",
    ValueError: "value_error", TypeError: "type_error", KeyError: "key_error",
    OSError: "os_error", RuntimeError: "runtime_error",
}
STAGES = frozenset(("snapshot_init", "snapshot_heads", "approvals",
    "intake_registry", "name_index", "coverage", "eligible_sources",
    "official_checks", "final_heads"))
PREFIX = "Durable event audit refused; no publication; stage="


def main():
    phase = "import"
    try:
        from scripts import music_concerts_durable_audit as audit
        phase = "execution"
        audit.main()
    except SystemExit as exc:
        # Never echo arbitrary SystemExit payloads.
        if type(exc.code) is str and exc.code in {PREFIX+s for s in STAGES}:
            print(exc.code, file=sys.stderr)
        else:
            print("audit_entrypoint=" + phase + ":system_exit", file=sys.stderr)
        return 1
    except Exception as exc:
        print("audit_entrypoint=" + phase + ":" +
              ERROR_TYPES.get(type(exc), "unexpected_error"), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
