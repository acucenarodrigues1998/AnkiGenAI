$ErrorActionPreference = "Stop"
$SrcPath = Join-Path $PSScriptRoot "../src"
$REGION = "us-east-1"
$ACCOUNT_ID = aws sts get-caller-identity --query Account --output text
$IMAGE_TAG = "latest"

Write-Host "Building and Pushing Docker Images to Region: $REGION"
Write-Host "Account ID: $ACCOUNT_ID"

Write-Host "Logging into ECR..."
aws ecr get-login-password --region $REGION | docker login --username AWS --password-stdin "$ACCOUNT_ID.dkr.ecr.$REGION.amazonaws.com"

function Invoke-BuildAndPushImage {
    param(
        [string]$lambda_path,
        [string]$account_id,
        [string]$region,
        [string]$image_tag,
        [string]$script_root
    )

    $lambda_name = Split-Path $lambda_path -Leaf
    $REPO_NAME = $lambda_name
    $ECR_URI = "$account_id.dkr.ecr.$region.amazonaws.com/$REPO_NAME"

    Write-Host "--- Building and Pushing $lambda_name ---"

    docker build --platform linux/amd64 --provenance=false `
        -t "$ECR_URI`:$image_tag" `
        -f "$lambda_path/Dockerfile" `
        "$script_root/.."

    docker push "$ECR_URI`:$image_tag"

    Write-Host "Successfully pushed $lambda_name to ECR"
}

Write-Host "--- Starting Build and Push Process ---"

$lambda_paths = @(
    (Join-Path $SrcPath "api_gateway/event_controller"),
    (Join-Path $SrcPath "processing/notes_cards_generation"),
    (Join-Path $SrcPath "processing/image_download"),
    (Join-Path $SrcPath "processing/audio_generation"),
    (Join-Path $SrcPath "processing/apkg_generation"),
    (Join-Path $SrcPath "api_gateway/upload_input_images"),
    (Join-Path $SrcPath "api_gateway/get_deck_download"),
    (Join-Path $SrcPath "api_gateway/get_job_status"),
    (Join-Path $SrcPath "api_gateway/list_decks")
)

foreach ($lambda_path in $lambda_paths) {
    if (Test-Path $lambda_path) {
        Invoke-BuildAndPushImage `
            -lambda_path $lambda_path `
            -account_id $ACCOUNT_ID `
            -region $REGION `
            -image_tag $IMAGE_TAG `
            -script_root $PSScriptRoot
    } else {
        Write-Host "Warning: Lambda path not found: $lambda_path"
    }
}

Write-Host "--- Build and Push Complete ---"
Write-Host "All Docker images have been pushed to ECR successfully."
