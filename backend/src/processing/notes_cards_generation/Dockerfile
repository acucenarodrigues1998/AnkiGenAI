FROM public.ecr.aws/lambda/python:3.14

# Copy requirements.txt
COPY src/processing/notes_cards_generation/requirements.txt ${LAMBDA_TASK_ROOT}

# Install the specified packages with optimizations
RUN pip install --no-cache-dir -r requirements.txt && \
    pip cache purge

# Copy function code
COPY src/processing/notes_cards_generation/ ${LAMBDA_TASK_ROOT}

# Set the CMD to your handler
CMD [ "lambda_function.lambda_handler" ]
