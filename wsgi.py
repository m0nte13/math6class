"""Точка входа для Flask CLI, gunicorn и PythonAnywhere."""
from app import create_app

app = create_app()

if __name__ == "__main__":
    app.run(debug=True)
