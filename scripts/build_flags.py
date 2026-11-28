from pathlib import Path


Import("env")

for key, replacement in (("PROJECT_DIR", "."), ("PROJECT_PACKAGES_DIR", "packages")):
    prefix = Path(env.subst(f"${key}")).as_posix()
    env.Append(CCFLAGS=[f"-ffile-prefix-map={prefix}={replacement}"])
