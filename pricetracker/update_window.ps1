# Το παράθυρο «Γίνεται ενημέρωση». Το ανοίγει το updatewindow.py. Διαβάζει την κατάσταση από
# αρχείο και, αφού κλείσει η εφαρμογή, τρέχει τον εγκαταστάτη. Windows PowerShell 5.1.
# Κωδικός εξόδου: 10 = ο χρήστης διάλεξε «Κλείσιμο χωρίς ενημέρωση» ή «Ακύρωση», 2 = απέτυχε ο εγκαταστάτης.
param(
  [switch]$Launch,
  [string]$AppName,
  [string]$AppPath,
  [string]$StatusFile,
  [string]$ShownFile,
  [string]$LogFile,
  [int]$AppPid
)
$ErrorActionPreference = 'Stop'

# Μία παράμετρος με τους κανόνες εισαγωγικών των Windows (διαδρομές με κενά).
function ConvertTo-Argument([string]$value) {
  if ($value -ne '' -and $value -notmatch '[\s"]') { return $value }
  $escaped = $value -replace '(\\*)"', '$1$1\"' -replace '(\\+)$', '$1$1'
  return '"' + $escaped + '"'
}

if ($Launch) {
  # Το ίδιο το παράθυρο τρέχει σε δεύτερη διεργασία: ό,τι ξεκινά από εδώ δεν κλείνει μαζί με την εφαρμογή.
  # Αυτή η πρώτη διεργασία περιμένει μόνο για να δώσει στην εφαρμογή τον κωδικό εξόδου.
  $info = New-Object System.Diagnostics.ProcessStartInfo
  $info.FileName = [System.Diagnostics.Process]::GetCurrentProcess().MainModule.FileName
  $list = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath, '-AppName', $AppName,
    '-StatusFile', $StatusFile, '-ShownFile', $ShownFile, '-LogFile', $LogFile, '-AppPid', "$AppPid")
  if ($AppPath) { $list += @('-AppPath', $AppPath) }
  $info.Arguments = ($list | ForEach-Object { ConvertTo-Argument $_ }) -join ' '
  $info.UseShellExecute = $false
  $info.CreateNoWindow = $true
  $window = [System.Diagnostics.Process]::Start($info)
  $window.WaitForExit()
  exit $window.ExitCode
}

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

function Write-Log([string]$text) {
  try { [IO.File]::AppendAllText($LogFile, (Get-Date -Format o) + ' ' + $text + "`r`n") } catch {}
}

# $null όταν το αρχείο λείπει ή γράφεται εκείνη τη στιγμή: ξαναδιαβάζεται στον επόμενο χτύπο.
function Read-Status {
  try {
    $stream = New-Object IO.FileStream($StatusFile, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]'ReadWrite, Delete')
    try { return ((New-Object IO.StreamReader($stream, [Text.Encoding]::UTF8)).ReadToEnd() | ConvertFrom-Json) }
    finally { $stream.Dispose() }
  } catch { return $null }
}

# Η εφαρμογή που μας άνοιξε. Κρατάμε το ίδιο το process, ώστε να μη μας ξεγελάσει ένα PID που ξαναδόθηκε.
$app = $null
try { $app = [Diagnostics.Process]::GetProcessById($AppPid); $null = $app.Handle } catch {}
function Test-App {
  if ($null -eq $app) { return $false }
  try { return (-not $app.HasExited) } catch { return $false }
}

# «installing.json»: όσο το ανανεώνουμε, η εφαρμογή που ανοίγει κάνει στην άκρη και αφήνει το «reopen»
# (δες opened_during_install στο updatewindow.py).
$markerFile = Join-Path (Split-Path -Parent $StatusFile) 'installing.json'
$reopenFile = Join-Path (Split-Path -Parent $StatusFile) 'reopen'

# Οι κλήσεις των Windows για τον τερματισμό. Μεταγλωττίζονται μόλις φανεί το παράθυρο: όταν έρθει ο τερματισμός
# μπορεί να είναι αργά για να ξεκινήσει ο μεταγλωττιστής.
function Initialize-Native {
  if ('UpdateWindow.Native' -as [type]) { return $true }
  try {
    Add-Type -Namespace UpdateWindow -Name Native -MemberDefinition @'
[DllImport("user32.dll")] public static extern int GetSystemMetrics(int index);
[DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern bool ShutdownBlockReasonCreate(IntPtr window, string reason);
[DllImport("user32.dll")] public static extern bool ShutdownBlockReasonDestroy(IntPtr window);
[DllImport("kernel32.dll")] public static extern bool SetProcessShutdownParameters(uint level, uint flags);
'@
    # Τα Windows ρωτούν πρώτα όσους έχουν ψηλό επίπεδο: το παράθυρο πριν από τον εγκαταστάτη (0x280).
    Write-Log "shutdown order $([UpdateWindow.Native]::SetProcessShutdownParameters(0x3FF, 0))"
    return $true
  } catch { Write-Log "shutdown check failed $($_.Exception.Message)"; return $false }
}
# Nonzero GetSystemMetrics(SM_SHUTTINGDOWN): τα Windows τερματίζουν ή ο χρήστης αποσυνδέεται.
function Test-ShuttingDown { return ((Initialize-Native) -and [UpdateWindow.Native]::GetSystemMetrics(0x2000) -ne 0) }

$downloadFailed = 'Δεν κατέβηκε η ενημέρωση. Θα ξαναδοκιμάσω την επόμενη φορά.'
$installFailed = 'Η ενημέρωση δεν ολοκληρώθηκε. Μπορείς να ξαναδοκιμάσεις με «Εγκατάσταση τώρα».'
$script:screen = ''          # download, install ή error
$script:code = 0
$script:closing = $false
$script:installer = $null
$script:install = $null      # η κατάσταση με την οποία ξεκίνησε ο εγκαταστάτης
$script:reopen = $false      # ο χρήστης άνοιξε το πρόγραμμα όσο γινόταν η εγκατάσταση
$script:shutdown = $false    # τα Windows ζήτησαν να κλείσουμε: κανένας εγκαταστάτης από εδώ και πέρα
$script:held = $false        # ζητήθηκε τερματισμός όσο έτρεχε ο εγκαταστάτης και τα Windows περιμένουν
$script:marked = $false      # υπάρχει το δικό μας «installing.json»
$script:waitingSince = $null
$script:retried = $false     # ο εγκαταστάτης ξαναδοκιμάζεται μόνο μία φορά
$script:retryAt = $null      # πότε
$script:appArgs = @()        # οι διακόπτες με τους οποίους άνοιξε το πρόγραμμα, για να ξανανοίξει με τους ίδιους

[System.Windows.Forms.Application]::EnableVisualStyles()
$form = New-Object System.Windows.Forms.Form
$form.Text = 'Γίνεται ενημέρωση'
$form.ClientSize = New-Object System.Drawing.Size(470, 190)
$form.FormBorderStyle = 'FixedDialog'
$form.MaximizeBox = $false
$form.StartPosition = 'CenterScreen'
$form.TopMost = $true
$form.Font = New-Object System.Drawing.Font('Segoe UI', 10)

function New-Label([int]$top, [int]$height) {
  $label = New-Object System.Windows.Forms.Label
  $label.Left = 20; $label.Top = $top; $label.Width = 430; $label.Height = $height
  $form.Controls.Add($label)
  return $label
}
$heading = New-Label 14 24
$heading.Text = $AppName
$heading.Font = New-Object System.Drawing.Font('Segoe UI', 11, [System.Drawing.FontStyle]::Bold)
$main = New-Label 44 24
$bar = New-Object System.Windows.Forms.ProgressBar
$bar.Left = 20; $bar.Top = 74; $bar.Width = 430; $bar.Height = 16
$form.Controls.Add($bar)
$note = New-Label 100 40
$button = New-Object System.Windows.Forms.Button
$button.AutoSize = $true
$button.Height = 30
$button.Top = 148
$form.Controls.Add($button)

function Set-Button([string]$text) {
  $button.Visible = [bool]$text
  if ($text) { $button.Text = $text; $button.Left = 450 - $button.PreferredSize.Width }
}
function Get-Note($status) {
  if ($status.relaunch) { return 'Η εφαρμογή θα ανοίξει ξανά μόλις τελειώσει η ενημέρωση.' }
  return 'Η εφαρμογή θα κλείσει μόλις τελειώσει η ενημέρωση.'
}
function Show-Download($status) {
  if ($script:screen -ne 'download') {
    Write-Log 'phase download'; $script:screen = 'download'
    # Μετά το «Εγκατάσταση τώρα» το ίδιο κουμπί σας γυρίζει στο πρόγραμμα.
    if ($status.relaunch) { Set-Button 'Ακύρωση' } else { Set-Button 'Κλείσιμο χωρίς ενημέρωση' }
  }
  $percent = [Math]::Max(0, [Math]::Min(100, [int]$status.percent))
  $main.Text = "Νέα έκδοση $($status.version) · Λήψη $percent%"
  $note.Text = Get-Note $status
  $bar.Value = $percent
}
function Show-Install($status) {
  # Η σημείωση αλλάζει αν ο χρήστης ξανανοίξει το πρόγραμμα όσο το παράθυρο το περιμένει να κλείσει.
  $note.Text = Get-Note $status
  if ($script:screen -eq 'install') { return }
  Write-Log 'phase install'
  $script:screen = 'install'
  $main.Text = "Νέα έκδοση $($status.version) · Γίνεται εγκατάσταση…"
  $bar.Style = 'Marquee'
  Set-Button ''
}
function Show-Failure([string]$text, [int]$code) {
  $script:screen = 'error'
  $script:code = $code
  $bar.Visible = $false
  $note.Visible = $false
  $main.Height = 80
  $main.Text = $text
  Set-Button 'Κλείσιμο'
}
function Close-Window([int]$code) {
  $script:code = $code
  $script:closing = $true
  $timer.Stop()
  $form.Close()
}

# Το σημάδι μπαίνει πριν καν κλείσει η εφαρμογή, ώστε να μη μένει κενό ως την εκκίνηση του εγκαταστάτη.
function Hold-Marker($status) {
  try {
    if ($script:marked) { [IO.File]::SetLastWriteTimeUtc($markerFile, [DateTime]::UtcNow); return }
    Remove-Item -LiteralPath $reopenFile -Force -ErrorAction SilentlyContinue
    [IO.File]::WriteAllText($markerFile, (ConvertTo-Json @{ version = [string]$status.version }))
    $script:marked = $true
  } catch { Write-Log "error $($_.Exception.Message)" }
}
function Remove-Marker {
  Remove-Item -LiteralPath $markerFile, $reopenFile -Force -ErrorAction SilentlyContinue
  $script:marked = $false
}
# Όσο τρέχει ο εγκαταστάτης ο τερματισμός περιμένει: αν τον κόψει στη μέση, μπορεί να μείνετε χωρίς πρόγραμμα.
# Από την οθόνη των Windows ο χρήστης μπορεί πάντα να τερματίσει ούτως ή άλλως.
function Block-Shutdown {
  if (-not (Initialize-Native)) { return }
  Write-Log "shutdown blocked $([UpdateWindow.Native]::ShutdownBlockReasonCreate($form.Handle, 'Γίνεται ενημέρωση. Περιμένετε να τελειώσει.'))"
}
function Unblock-Shutdown {
  if ('UpdateWindow.Native' -as [type]) { [void][UpdateWindow.Native]::ShutdownBlockReasonDestroy($form.Handle) }
}
function Start-App {
  try {
    $start = @{ FilePath = $AppPath }
    if ($script:appArgs.Count) { $start.ArgumentList = ($script:appArgs | ForEach-Object { ConvertTo-Argument $_ }) -join ' ' }
    Start-Process @start
    Write-Log 'program opened again'
    return $true
  } catch { Write-Log "program not opened $($_.Exception.Message)"; return $false }
}
# Μετά το «Εγκατάσταση τώρα», ή αν ο χρήστης το άνοιξε στο μεταξύ, το πρόγραμμα ξανανοίγει και όταν αποτύχουμε.
function Fail-Install([bool]$open) {
  Show-Failure $installFailed 2
  if (-not $open -or (Test-App) -or (Test-ShuttingDown)) { return }
  if (Start-App) { $main.Text = "$installFailed Η εφαρμογή ανοίγει ξανά." }
  else { $main.Text = "$installFailed Αν η εφαρμογή δεν ανοίγει από τη συντόμευση, εγκατάστησέ την ξανά." }
}

# Χωρίς -Wait: αυτό θα περίμενε και την εφαρμογή που ο εγκαταστάτης ξανανοίγει.
function Start-Installer($status) {
  if (Test-ShuttingDown) { Write-Log 'shutdown, not installing'; Close-Window 0; return }
  $script:install = $status
  try {
    Block-Shutdown
    $arguments = (@($status.args) | ForEach-Object { ConvertTo-Argument $_ }) -join ' '
    $script:installer = Start-Process -FilePath $status.installer -ArgumentList $arguments -PassThru
    $null = $script:installer.Handle   # χωρίς αυτό το ExitCode μένει κενό
  } catch {
    Write-Log "install failed $($_.Exception.Message)"
    Unblock-Shutdown
    $asked = Test-Path -LiteralPath $reopenFile
    Remove-Marker
    Fail-Install ($asked -or [bool]$status.relaunch)
  }
}

function Watch-Reopen {
  if (-not $script:reopen -and (Test-Path -LiteralPath $reopenFile)) {
    $script:reopen = $true
    Write-Log 'opened by the user during the install'
    $note.Text = 'Η εφαρμογή θα ανοίξει ξανά μόλις τελειώσει η ενημέρωση.'
    $form.Activate()
  }
}

# Όσο τρέχει ο εγκαταστάτης: κρατάμε το σημάδι φρέσκο και βλέπουμε αν ο χρήστης άνοιξε το πρόγραμμα.
function Watch-Installer {
  Watch-Reopen
  if (-not $script:installer.HasExited) { Hold-Marker $script:install; return }
  $result = $script:installer.ExitCode
  $script:installer = $null
  if (Test-Path -LiteralPath $reopenFile) { $script:reopen = $true }   # άνοιγμα την τελευταία στιγμή
  # Κωδικός 5: κάτι κρατούσε τα αρχεία και ο εγκαταστάτης αναίρεσε ό,τι είχε κάνει. Συνήθως είναι η εφαρμογή που
  # μόλις άνοιξε ο χρήστης: την αφήνουμε να φύγει και ξαναδοκιμάζουμε μία φορά. Το σημάδι μένει.
  if ($result -eq 5 -and -not $script:retried -and -not $script:held -and $script:install.retryArgs) {
    Write-Log 'install failed 5, trying again'
    $script:retried = $true
    $script:retryAt = (Get-Date).AddSeconds(5)
    Unblock-Shutdown
    return
  }
  # Το σημάδι φεύγει πριν ανοίξουμε οτιδήποτε: αλλιώς η παλιά έκδοση θα ξαναέκανε στην άκρη.
  Remove-Marker
  Unblock-Shutdown
  if ($script:held) {
    # Τα Windows περίμεναν εμάς: φεύγουμε αμέσως, χωρίς μήνυμα και χωρίς να ανοίξουμε τίποτα.
    if ($result -ne 0) { Write-Log "install failed $result"; Close-Window 2 } else { Write-Log 'installed'; Close-Window 0 }
    return
  }
  if ($result -ne 0) { Write-Log "install failed $result"; Fail-Install ($script:reopen -or [bool]$script:install.relaunch); return }
  # Μετά το «Εγκατάσταση τώρα», ή αν ο χρήστης την άνοιξε στο μεταξύ, η εφαρμογή ανοίγει από εδώ.
  if ($script:reopen -or [bool]$script:install.relaunch) { $null = Start-App }
  Write-Log 'installed'
  Close-Window 0
}

function Step-Window {
  if ($script:installer) { Watch-Installer; return }
  if ($script:shutdown) { Close-Window 0; return }
  if ($script:retryAt) {
    Hold-Marker $script:install
    Watch-Reopen
    if ((Get-Date) -lt $script:retryAt) { return }
    $script:retryAt = $null
    $script:install.args = $script:install.retryArgs
    Start-Installer $script:install
    return
  }
  # Πρώτα αν ζει η εφαρμογή και μετά η κατάσταση: ό,τι έγραψε πριν κλείσει θα το δούμε.
  $alive = Test-App
  $status = Read-Status
  if ($null -eq $status) { return }
  if ($null -ne $status.appArgs) { $script:appArgs = @($status.appArgs) }
  if ($status.phase -eq 'cancelled') { Close-Window 0; return }
  if ($script:screen -eq 'error') { return }
  if ($status.phase -eq 'failed' -or ($status.phase -eq 'download' -and -not $alive)) {
    Write-Log 'failed'
    Show-Failure $downloadFailed 0
    return
  }
  if ($status.phase -eq 'download') { Show-Download $status; return }
  Show-Install $status
  if (-not $status.installer) {
    if (-not $alive) { Write-Log 'install failed no installer'; Show-Failure $installFailed 2 }
    return
  }
  Hold-Marker $status
  # Ο εγκαταστάτης ξεκινά αφού κλείσει η εφαρμογή. Αν εκείνη κολλήσει, μετά από ένα λεπτό την κλείνει ο ίδιος.
  if ($null -eq $script:waitingSince) { $script:waitingSince = Get-Date }
  if (-not $alive -or ((Get-Date) - $script:waitingSince).TotalSeconds -gt 60) { Start-Installer $status }
}

$first = Read-Status
if ($first -and $first.phase -eq 'cancelled') {
  Remove-Item -LiteralPath $StatusFile -Force -ErrorAction SilentlyContinue
  exit 0
}

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 300
$timer.Add_Tick({ try { Step-Window } catch { Write-Log "error $($_.Exception.Message)" } })

$button.Add_Click({ Write-Log "button $script:screen"; if ($script:screen -eq 'download') { Close-Window 10 } else { Close-Window $script:code } })
$form.Add_FormClosing({
  param($source, $e)
  if ($script:closing) { return }
  if ($e.CloseReason -eq [System.Windows.Forms.CloseReason]::WindowsShutDown) {
    if ($script:installer) {
      if (-not $script:held) { Write-Log 'shutdown waits for the installer' }
      $script:held = $true
      $e.Cancel = $true
      return
    }
    # Τα Windows ρωτούν πριν ξεκινήσει ο εγκαταστάτης: δεν τους εμποδίζουμε και δεν τον ξεκινάμε πια.
    Write-Log 'shutdown, not installing'
    $script:shutdown = $true
    return
  }
  if ($script:screen -eq 'download') { $script:code = 10 }
  elseif ($script:screen -eq 'install') { $e.Cancel = $true }   # η εγκατάσταση δεν διακόπτεται
})
$form.Add_Shown({
  try { Step-Window } catch { Write-Log "error $($_.Exception.Message)" }
  try { [IO.File]::WriteAllText($ShownFile, '') } catch { Write-Log "error $($_.Exception.Message)" }
  $form.Activate()
  $null = Initialize-Native
  if (-not $script:closing) { $timer.Start() }
})

[void]$form.ShowDialog()
$timer.Stop()
if ($script:marked) { Remove-Marker }
Remove-Item -LiteralPath $StatusFile, $ShownFile -Force -ErrorAction SilentlyContinue
exit $script:code
