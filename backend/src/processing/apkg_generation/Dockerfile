FROM public.ecr.aws/lambda/python:3.14

COPY src/processing/apkg_generation/requirements.txt ${LAMBDA_TASK_ROOT}

RUN pip install --no-cache-dir -r requirements.txt && \
    pip cache purge

COPY src/processing/apkg_generation/ ${LAMBDA_TASK_ROOT}

CMD [ "lambda_function.lambda_handler" ]
