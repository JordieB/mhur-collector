"""Player messages for a single watch session."""

from datetime import datetime


def show(message, level="INFO"):
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {level} {message}", flush=True)
