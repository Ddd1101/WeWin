from django.db import models


class MediaObject(models.Model):
    name = models.CharField(max_length=512, unique=True)
    sha256 = models.CharField(max_length=64, blank=True)
    size = models.PositiveBigIntegerField(default=0)
    state = models.CharField(max_length=16, default='active')
    generation = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'media_object'


class MediaReplica(models.Model):
    media = models.ForeignKey(MediaObject, on_delete=models.CASCADE, related_name='replicas')
    node_id = models.CharField(max_length=64)
    generation = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=16, default='pending')
    attempts = models.PositiveIntegerField(default=0)
    due_at = models.DateTimeField()
    lease_until = models.DateTimeField(null=True, blank=True)
    lease_token = models.CharField(max_length=32, blank=True)
    last_error = models.CharField(max_length=160, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'media_replica'
        constraints = [models.UniqueConstraint(fields=['media', 'node_id'], name='unique_media_replica_node')]
        indexes = [models.Index(fields=['status', 'due_at'], name='media_replica_due')]
