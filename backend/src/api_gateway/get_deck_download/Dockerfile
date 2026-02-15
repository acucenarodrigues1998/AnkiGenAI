FROM public.ecr.aws/lambda/python:3.14

COPY src/api_gateway/get_deck_download/requirements.txt ${LAMBDA_TASK_ROOT}

RUN pip install --no-cache-dir -r requirements.txt && \
    pip cache purge

COPY src/api_gateway/get_deck_download/ ${LAMBDA_TASK_ROOT}

CMD [ "lambda_function.lambda_handler" ]
