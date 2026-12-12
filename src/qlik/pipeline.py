"""Run all three layers for one Qlik Sense app."""
from src.migrator.package import build_project
from src.migrator.pipeline import Migration
from src.migrator.validate import validate
from .convert import convert
from .reader import read_app


def migrate_qlik(data, filename, overrides=None, data_folder="", extra_files=()):
    plan = convert(read_app(data, filename, extra_files), overrides, data_folder)
    files = build_project(plan)
    return Migration(plan, files, validate(files, plan))
