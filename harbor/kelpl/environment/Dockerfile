# SPDX-License-Identifier: Apache-2.0
# KelpLedger offline task environment: pinned base image, non-root, read-only friendly.
FROM python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /task
COPY seedgen.py bootstrap.py /task/
COPY kelpl /task/kelpl
COPY data /task/data
USER 10001:10001
ENTRYPOINT ["python", "/task/bootstrap.py", "--container"]
