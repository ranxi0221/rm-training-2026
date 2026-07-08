from setuptools import setup, find_packages

package_name = "pnp_pose_estimation"

setup(
    name=package_name,
    version="0.1.0",
    packages=find_packages(),
    data_files=[
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", ["launch/pnp.launch.py"]),
        ("share/" + package_name + "/config", [
            "config/camera.yaml",
            "config/camera_mind.yaml",
            "config/camera_hik.yaml",
            "config/target_board.yaml",
        ]),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    entry_points={
        "console_scripts": [
            "pnp_node = pnp_pose_estimation.pnp_node:main",
            "hik_camera_node = pnp_pose_estimation.hik_camera_node:main",
        ],
    },
)
