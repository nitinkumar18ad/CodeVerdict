from codeverdict_storage import vector_ready

if __name__ == "__main__" and not vector_ready(initialize=True):
    raise SystemExit("Incompatible vector configuration. Existing collection left intact.")
