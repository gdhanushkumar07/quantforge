param([ValidateSet('gemini','cf')][string]$Provider='gemini')
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$form=New-Object System.Windows.Forms.Form
$form.Text='QuantForge | Private provider setup'
$form.ClientSize=New-Object Drawing.Size(500,240)
$form.StartPosition='CenterScreen'
$form.TopMost=$true
$label=New-Object Windows.Forms.Label
$label.SetBounds(16,12,465,55)
$label.Text=if($Provider -eq 'gemini'){'Google AI Studio - Gemini API key. Use a Free Tier project with billing OFF.'}else{'Cloudflare Workers Free - API token, then 32-character account ID.'}
$form.Controls.Add($label)
$secret=New-Object Windows.Forms.TextBox
$secret.UseSystemPasswordChar=$true
$secret.SetBounds(16,70,460,28)
$form.Controls.Add($secret)
$id=New-Object Windows.Forms.TextBox
$id.SetBounds(16,100,460,28)
$id.Visible=$Provider -eq 'cf'
$form.Controls.Add($id)
$check=New-Object Windows.Forms.CheckBox
$check.Text='Free plan verified. Save encrypted locally, test with a short request and upload to my AWS demo as a SecureString.'
$check.SetBounds(16,130,465,55)
$form.Controls.Add($check)
$button=New-Object Windows.Forms.Button
$button.Text='Save'
$button.SetBounds(350,190,120,34)
$button.Add_Click({
    if (!$check.Checked -or $secret.Text.Trim() -notmatch '^[!-~]{20,500}$' -or ($Provider -eq 'cf' -and $id.Text.Trim() -notmatch '^[a-fA-F0-9]{32}$')){
        [void][Windows.Forms.MessageBox]::Show('Check the credentials and confirm the free plan.');return
    }
    $form.DialogResult='OK'
})
$form.Controls.Add($button)
try {
    if($form.ShowDialog() -ne 'OK'){throw 'Cancelled'}
    $payload=@{key=$secret.Text.Trim();account=$id.Text.Trim();free=$true}|ConvertTo-Json -Compress
    $cipher=ConvertTo-SecureString -String $payload -AsPlainText -Force | ConvertFrom-SecureString
    Set-Content -LiteralPath ".\data\$Provider.dpapi" -Value $cipher -Encoding Ascii
    Write-Output "Encrypted $Provider for this Windows user"
} finally {$secret.Clear();$form.Dispose()}
