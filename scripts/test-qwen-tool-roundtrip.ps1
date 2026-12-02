# NOVA M0.2 — Safe Ollama tool round-trip smoke test
# PowerShell 5.1 compatible. This uses a MOCK lookup function only.
# It does not read/write files, execute shell commands, or modify your projects.

$ErrorActionPreference = 'Stop'
$endpoint = 'http://localhost:11434/api/chat'
$model = 'qwen3.5:9b'

$toolDefinition = @{
    type = 'function'
    function = @{
        name = 'lookup_project'
        description = 'Look up a project by its name in a mock test registry.'
        parameters = @{
            type = 'object'
            properties = @{
                project_name = @{
                    type = 'string'
                    description = 'Name of the project to look up.'
                }
            }
            required = @('project_name')
        }
    }
}

$messages = @(
    @{
        role = 'user'
        content = 'Use lookup_project exactly once with project_name set to NOVA. Then report the returned result. Do not call any other tool.'
    }
)

$firstPayload = @{
    model = $model
    stream = $false
    keep_alive = '2m'
    options = @{
        num_ctx = 4096
        num_predict = 160
        temperature = 0
    }
    messages = $messages
    tools = @($toolDefinition)
}

try {
    Write-Host '[1/4] Sending request to local Ollama...' -ForegroundColor Cyan
    $firstBody = $firstPayload | ConvertTo-Json -Depth 30
    $firstResponse = Invoke-RestMethod -Uri $endpoint -Method Post -ContentType 'application/json' -Body $firstBody -TimeoutSec 180

    $calls = @($firstResponse.message.tool_calls)
    if ($calls.Count -ne 1) {
        throw "Expected exactly one tool call; received $($calls.Count). Inspect the model response before changing anything."
    }

    $call = $calls[0]
    $toolName = [string]$call.function.name
    $toolArgs = $call.function.arguments
    if ($toolName -ne 'lookup_project') {
        throw "Unexpected tool requested: $toolName"
    }
    if ([string]$toolArgs.project_name -ne 'NOVA') {
        throw "Unexpected project_name argument: $($toolArgs.project_name)"
    }

    Write-Host '[2/4] PASS: Qwen generated the expected tool call.' -ForegroundColor Green
    Write-Host "      Tool: $toolName"
    Write-Host "      Argument: project_name=$($toolArgs.project_name)"

    # Safe mock execution. No actual project lookup or filesystem access occurs.
    $mockResult = @{
        project_name = 'NOVA'
        found = $true
        note = 'This is a simulated result from the M0.2 test registry. No files were accessed.'
    }
    $mockResultJson = $mockResult | ConvertTo-Json -Compress -Depth 10

    # Keep the assistant tool-call message in memory for this request only.
    # Do not print or persist its optional raw 'thinking' field.
    $messages += $firstResponse.message
    $messages += @{
        role = 'tool'
        tool_name = $toolName
        content = $mockResultJson
    }

    Write-Host '[3/4] Mock tool executed; sending its result back to Qwen...' -ForegroundColor Cyan
    $secondPayload = @{
        model = $model
        stream = $false
        keep_alive = '2m'
        options = @{
            num_ctx = 4096
            num_predict = 160
            temperature = 0
        }
        messages = $messages
        tools = @($toolDefinition)
    }

    $secondBody = $secondPayload | ConvertTo-Json -Depth 30
    $secondResponse = Invoke-RestMethod -Uri $endpoint -Method Post -ContentType 'application/json' -Body $secondBody -TimeoutSec 180

    # PowerShell 5.1 can count @($null) as one item. Filter null explicitly
    # so a normal final response with tool_calls = null is not misclassified.
    $remainingCalls = @()
    if ($null -ne $secondResponse.message.tool_calls) {
        $remainingCalls = @($secondResponse.message.tool_calls | Where-Object { $null -ne $_ })
    }
    if ($remainingCalls.Count -gt 0) {
        Write-Host '[4/4] PARTIAL: Qwen requested another tool call instead of finishing.' -ForegroundColor Yellow
        Write-Host '      The response may require a bounded multi-step agent loop.'
        Write-Host ($secondResponse.message | Select-Object role, content, tool_calls | ConvertTo-Json -Depth 12)
        exit 2
    }

    $finalText = [string]$secondResponse.message.content
    if ([string]::IsNullOrWhiteSpace($finalText)) {
        Write-Host '[4/4] PARTIAL: No final user-facing content was returned.' -ForegroundColor Yellow
        Write-Host '      Check the installed Ollama/model behaviour before proceeding.'
        exit 2
    }

    Write-Host '[4/4] PASS: Qwen received the tool result and produced a final response.' -ForegroundColor Green
    Write-Host ''
    Write-Host 'Final response:' -ForegroundColor Cyan
    Write-Host $finalText
    Write-Host ''
    Write-Host 'Overall result: TOOL ROUND-TRIP PASS (mock tool only; no system changes).' -ForegroundColor Green
}
catch {
    Write-Host "TEST FAILED: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host 'Check that Ollama is running and qwen3.5:9b is available.' -ForegroundColor Yellow
    exit 1
}
