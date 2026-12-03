# Contributing

Contributions are welcome! To contribute to this repository:

1. **Pull / Sync `main`**:
   ```bash
   git checkout main
   git pull origin main
   ```
2. **Create a feature branch**:
   ```bash
   git checkout -b feat/your-feature-name
   ```
3. **Sync your environment and run verification checks**:
   ```bash
   uv sync
   uv run python -B -m compileall -q src tests scripts
   uv run python -B -m unittest discover -s tests -v
   ```
4. **Stage and commit your changes** (stage explicit files rather than `git add .` so local runtime artifacts are never accidentally included):
   ```bash
   git add <changed-files>
   git commit -m "Describe your change"
   git push -u origin feat/your-feature-name
   ```
5. **Open a Pull Request (Merge Request)** against `main` describing what changed and how you tested it.
