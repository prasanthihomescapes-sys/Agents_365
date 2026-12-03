ARG STUDIO_BASE
FROM ${STUDIO_BASE} AS wheels
COPY requirements.lock /wheelhouse/requirements.lock
COPY wheels/ /wheelhouse/wheels/
RUN python -m pip install --disable-pip-version-check --no-deps --no-index \
    --find-links=/wheelhouse/wheels --require-hashes --no-compile \
    --target=/studio-deps -r /wheelhouse/requirements.lock

FROM ${STUDIO_BASE}
COPY --from=wheels /studio-deps/ /usr/local/lib/python3.11/site-packages/
RUN python -m pip check && git --version
