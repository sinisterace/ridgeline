from setuptools import setup, find_packages

from ridgeline import __version__ as version

with open("README.md") as f:
    long_description = f.read()

setup(
    name="ridgeline",
    version=version,
    description="Stock-availability and draft purchase-order REST APIs for ERPNext, built for CRM-driven stockout alerts",
    long_description=long_description,
    long_description_content_type="text/markdown",
    author="sinisterace",
    url="https://github.com/sinisterace/ridgeline",
    license="MIT",
    packages=find_packages(),
    zip_safe=False,
    include_package_data=True,
    python_requires=">=3.10",
    install_requires=[],  # Frappe / ERPNext are provided by the bench
)
