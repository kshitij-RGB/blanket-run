# sam build runs this (BuildMethod: makefile). Wheels for Lambda arm64 / Python 3.14, without
# dependencies, so the layer adds ~1 MB instead of a second copy of botocore.
build-XRaySdkLayer:
	python3 -m pip install --quiet --no-deps --only-binary=:all: --platform manylinux2014_aarch64 \
		--python-version 3.14 --implementation cp -r requirements.txt -t "$(ARTIFACTS_DIR)/python"
