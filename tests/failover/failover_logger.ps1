# Failover test logger (Windows PowerShell).
# Sends GET /health to the ALB once a second and appends "time status" to
# failover_log.txt. Run it, terminate one expense-app instance in the EC2
# console, wait until the ASG has replaced it, then press Ctrl+C.
# Usage: cd $HOME\Desktop; .\failover_logger.ps1
$Alb = "http://expense-alb-1992791467.us-east-1.elb.amazonaws.com/health"
while ($true) {
  try { $c = (Invoke-WebRequest -Uri $Alb -UseBasicParsing -TimeoutSec 2).StatusCode } catch { $c = "ERR" }
  "$(Get-Date -Format HH:mm:ss) $c" | Tee-Object -FilePath failover_log.txt -Append
  Start-Sleep 1
}
