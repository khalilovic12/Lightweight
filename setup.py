"""
Post-install hook to display the DBCOST welcome banner.

This setup.py coexists with pyproject.toml. All package metadata lives in
pyproject.toml; this file only defines the cmdclass hooks that pip triggers
when installing in editable mode (pip install -e .).
"""

from setuptools import setup
from setuptools.command.develop import develop
from setuptools.command.install import install


def _print_banner() -> None:
    try:
        from dbcost.cli.banner import print_install_banner
        print_install_banner()
    except Exception:
        pass  # Never fail the install because of a banner error


class PostInstall(install):
    def run(self) -> None:
        super().run()
        _print_banner()


class PostDevelop(develop):
    def run(self) -> None:
        super().run()
        _print_banner()


setup(
    cmdclass={
        "install": PostInstall,
        "develop": PostDevelop,
    }
)
