"""Run all three layers for one workbook."""
from dataclasses import dataclass
from .convert import Plan, convert
from .package import build_project
from .parser import parse_workbook
from .validate import validate


@dataclass
class Migration:
    plan: Plan
    files: dict
    checks: list


def migrate(data, filename, overrides=None, data_folder=""):
    plan = convert(parse_workbook(data, filename), overrides, data_folder)
    files = build_project(plan)
    return Migration(plan, files, validate(files, plan))
