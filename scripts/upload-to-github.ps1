param(
    [string]$RepositoryUrl = 'https://github.com/CCL-0218/knowledge-agentic-rag-quality-guard.git'
)
$ErrorActionPreference = 'Stop'
$releaseRoot = Split-Path -Parent $PSScriptRoot

function Invoke-ReleaseGit {
    param([string[]]$GitArguments)
    & git @GitArguments
    if ($LASTEXITCODE -ne 0) {
        throw "Git command failed (exit $LASTEXITCODE). No force push was performed."
    }
}

try {
    Set-Location -LiteralPath $releaseRoot
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        throw 'Git is not installed. Install Git for Windows, then run this file again.'
    }
    if (-not (Test-Path -LiteralPath (Join-Path $releaseRoot '.gitignore'))) {
        throw 'The release .gitignore is missing. Run this script from the prepared release folder.'
    }
    Write-Host "Release folder: $releaseRoot"
    Write-Host "GitHub repository: $RepositoryUrl"
    if (-not (Test-Path -LiteralPath (Join-Path $releaseRoot '.git'))) {
        Invoke-ReleaseGit -GitArguments @('init', '-b', 'main')
    }
    $branch = & git symbolic-ref --short HEAD
    if ($LASTEXITCODE -ne 0 -or $branch -ne 'main') {
        throw 'The current branch is not main. No branch was changed automatically.'
    }
    $existingRemote = & git remote get-url origin 2>$null
    if ($LASTEXITCODE -ne 0) {
        Invoke-ReleaseGit -GitArguments @('remote', 'add', 'origin', $RepositoryUrl)
    } elseif ($existingRemote -ne $RepositoryUrl) {
        throw "The existing origin points to a different repository: $existingRemote"
    }
    $authorName = & git config --get user.name
    if (-not $authorName) {
        $authorName = Read-Host 'Commit author name [CCL-0218; press Enter to accept]'
        if (-not $authorName) { $authorName = 'CCL-0218' }
        Invoke-ReleaseGit -GitArguments @('config', '--local', 'user.name', $authorName)
    }
    $authorEmail = & git config --get user.email
    if (-not $authorEmail) {
        $authorEmail = Read-Host 'Commit email [CCL-0218@users.noreply.github.com; press Enter for privacy address]'
        if (-not $authorEmail) { $authorEmail = 'CCL-0218@users.noreply.github.com' }
        Invoke-ReleaseGit -GitArguments @('config', '--local', 'user.email', $authorEmail)
    }
    Invoke-ReleaseGit -GitArguments @('add', '--all')
    & git diff --cached --quiet
    $changesExit = $LASTEXITCODE
    if ($changesExit -eq 1) {
        Invoke-ReleaseGit -GitArguments @('commit', '-m', 'Release 1: datasets, retrieval evaluation and reports')
    } elseif ($changesExit -ne 0) {
        throw 'Unable to inspect staged changes.'
    }
    Write-Host ''
    Write-Host 'Uploading... If GitHub sign-in opens, sign in with the account that owns this repository.'
    Invoke-ReleaseGit -GitArguments @('-c', 'credential.interactive=true', 'push', '--set-upstream', 'origin', 'main')
    Write-Host ''
    Write-Host 'Upload completed. Refresh the GitHub repository page.' -ForegroundColor Green
    Write-Host ($RepositoryUrl -replace '\.git$', '')
    exit 0
} catch {
    Write-Host ''
    Write-Host ('Upload did not complete: ' + $_.Exception.Message) -ForegroundColor Red
    Write-Host 'Keep this window open and share the error text for troubleshooting.'
    exit 1
}
