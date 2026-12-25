"""Command-line entry point for the local collector."""

import sys

from .mhur import main as collect


def run(args):
    return collect(args)


def main():
    return run(sys.argv[1:])
