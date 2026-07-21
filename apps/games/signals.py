"""
Game 모델이 저장/삭제될 때마다 Elasticsearch 색인도 같이 갱신한다.
ES가 꺼져 있어도 elasticsearch_client 쪽에서 예외를 삼키므로 여기서는 신경 쓸 필요 없다.
"""
from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver

from .models import Game
from .services.elasticsearch_client import index_game, delete_game


@receiver(post_save, sender=Game)
def sync_game_to_elasticsearch(sender, instance: Game, **kwargs):
    index_game(instance)


@receiver(post_delete, sender=Game)
def remove_game_from_elasticsearch(sender, instance: Game, **kwargs):
    delete_game(instance.id)
