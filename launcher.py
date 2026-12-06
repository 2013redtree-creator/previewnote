"""PyInstaller entry point (the package uses relative imports, so it cannot be the script)."""
import multiprocessing

if __name__ == "__main__":
    # A spawned recognition child (worker.child_main) also starts here in the frozen exe.
    multiprocessing.freeze_support()
    from previewnote.gui import main
    main()
