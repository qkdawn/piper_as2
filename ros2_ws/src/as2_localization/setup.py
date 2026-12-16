from setuptools import setup

setup(
    name="as2_localization", version="0.1.0", packages=["as2_localization"],
    package_data={"as2_localization": ["navigate.xml"]},
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/as2_localization"]),
        ("share/as2_localization", ["package.xml"]),
    ],
    install_requires=["setuptools", "numpy"],
    entry_points={"console_scripts": ["offline_experiment = as2_localization.experiment:main"]},
)
