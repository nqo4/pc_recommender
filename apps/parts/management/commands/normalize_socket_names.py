"""
소켓 표기 불일치("LGA1150" vs "LGA 1150" 같은)를 정규화한다. 내용은 완전히
같은 소켓인데 공백 유무 때문에 트랙A 조건1(소켓 정확 일치)이 실패하는 사고를 막는다.

"LGA" 계열만 정규화 대상이다(예: "LGA1150" -> "LGA 1150"). AM4/AM5/FM2+/sTR5
등은 원래부터 공백 없이 쓰는 표기라 건드리지 않는다.

사용 예:
  python manage.py normalize_socket_names             # 미리보기만
  python manage.py normalize_socket_names --apply      # 실제로 저장
"""
import re

from django.core.management.base import BaseCommand

from apps.parts.models import PartCPU, PartMotherboard, PartCooler

_LGA_RE = re.compile(r"^LGA\s*-?\s*(\d.*)$", re.IGNORECASE)


def _normalize_socket(socket: str) -> str:
    if not socket:
        return socket
    m = _LGA_RE.match(socket.strip())
    if m:
        return f"LGA {m.group(1).strip()}"
    return socket.strip()


class Command(BaseCommand):
    help = "CPU/메인보드/쿨러의 소켓 표기를 정규화한다(LGA 계열 공백 통일)."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="실제로 저장(기본은 미리보기만)")

    def handle(self, *args, **options):
        changes = []

        for part in PartCPU.objects.all():
            normalized = _normalize_socket(part.socket)
            if normalized != part.socket:
                changes.append(("CPU", part, "socket", part.socket, normalized))

        for part in PartMotherboard.objects.all():
            normalized = _normalize_socket(part.socket)
            if normalized != part.socket:
                changes.append(("MOTHERBOARD", part, "socket", part.socket, normalized))

        cooler_changes = []
        for part in PartCooler.objects.all():
            if not part.supported_sockets:
                continue
            normalized_list = [_normalize_socket(s) for s in part.supported_sockets]
            if normalized_list != part.supported_sockets:
                cooler_changes.append((part, part.supported_sockets, normalized_list))

        self.stdout.write(f"CPU/메인보드 소켓 표기 변경 대상: {len(changes)}건")
        for category, part, field, old, new in changes[:50]:
            self.stdout.write(f"  [{category}][{part.id}] {part.name}: {old!r} -> {new!r}")
        if len(changes) > 50:
            self.stdout.write(f"  ... 외 {len(changes) - 50}건 더")

        self.stdout.write(f"\n쿨러 supported_sockets 변경 대상: {len(cooler_changes)}건")
        for part, old, new in cooler_changes[:20]:
            self.stdout.write(f"  [COOLER][{part.id}] {part.name}: {old} -> {new}")

        if options["apply"]:
            for category, part, field, old, new in changes:
                setattr(part, field, new)
                part.save(update_fields=[field])
            for part, old, new in cooler_changes:
                part.supported_sockets = new
                part.save(update_fields=["supported_sockets"])
            self.stdout.write(self.style.SUCCESS(
                f"\n{len(changes) + len(cooler_changes)}건 정규화 완료"
            ))
        elif changes or cooler_changes:
            self.stdout.write(self.style.WARNING("\n--apply 없이 실행해서 미리보기만 했습니다. 문제없으면 --apply로 다시 실행하세요."))
